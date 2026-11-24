import json
import os
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from quota_defer import router_cache_model
from job_cache_archive import (
    archive_job_cache, restore_job_cache, purge_job_cache, sweep_expired_archives,
    job_archive_path, scrub_stale_router_cache,
)


def init_db(path):
    with sqlite3.connect(path) as con:
        con.executescript('''
            CREATE TABLE _translationcache (
                id INTEGER PRIMARY KEY,
                translate_engine TEXT NOT NULL,
                translate_engine_params TEXT NOT NULL,
                original_text TEXT NOT NULL,
                translation TEXT NOT NULL,
                UNIQUE (translate_engine, translate_engine_params, original_text)
            );
        ''')


def insert_job_rows(db,job_id,rows):
    model=router_cache_model(job_id)
    with sqlite3.connect(db) as con:
        for original,translation in rows:
            con.execute('''INSERT INTO _translationcache
                (translate_engine,translate_engine_params,original_text,translation)
                VALUES (?,?,?,?)''',('openai',json.dumps({'model':model,'lang_in':'en','lang_out':'ja'}),original,translation))


def row_values(db):
    with sqlite3.connect(db) as con:
        return con.execute('SELECT original_text,translation FROM _translationcache ORDER BY original_text').fetchall()


class EncryptedJobArchiveTests(unittest.TestCase):
    KEY='6a' * 32
    KEY2='5c' * 32

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='pdftr-archive-test-')
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        self.db=self.path/'translation.sqlite'
        self.store=self.path/'archives'
        init_db(self.db)
        self.now=int(time.time())

    def test_job_isolation_encrypted_roundtrip_and_permissions(self):
        insert_job_rows(self.db,'job_a',[('private source alpha','日本語A'),('private source beta','日本語B')])
        insert_job_rows(self.db,'job_b',[('other user source','日本語C')])
        archive_job_cache('job_a',self.now+3600,self.KEY,self.db,self.store)
        file=job_archive_path('job_a',self.store)
        self.assertTrue(file.is_file())
        self.assertEqual(stat.S_IMODE(file.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode),0o700)
        self.assertNotIn(b'private source alpha',file.read_bytes())
        self.assertNotIn('日本語A'.encode(),file.read_bytes())
        purge_job_cache('job_a',self.db,self.store,delete_archive=False)
        self.assertEqual(row_values(self.db),[('other user source','日本語C')])
        # Durable encrypted archive remains after in-process SQLite scrubbing.
        self.assertEqual(restore_job_cache('job_a',self.now,self.KEY,self.db,self.store),2)
        self.assertEqual(row_values(self.db),[('other user source','日本語C'),('private source alpha','日本語A'),('private source beta','日本語B')])

    def test_tamper_or_wrong_key_fails_without_mutating_database(self):
        insert_job_rows(self.db,'job_a',[('secret passage','訳')])
        archive_job_cache('job_a',self.now+3600,self.KEY,self.db,self.store)
        snapshot=row_values(self.db)
        with self.assertRaises(ValueError):
            restore_job_cache('job_a',self.now,self.KEY2,self.db,self.store)
        self.assertEqual(row_values(self.db),snapshot)
        path=job_archive_path('job_a',self.store)
        data=bytearray(path.read_bytes())
        data[-1]^=1
        path.write_bytes(data)
        with self.assertRaises(ValueError):
            restore_job_cache('job_a',self.now,self.KEY,self.db,self.store)
        self.assertEqual(row_values(self.db),snapshot)

    def test_explicit_deletion_also_removes_archive_when_sqlite_is_missing(self):
        insert_job_rows(self.db,'job_a',[('private cache paragraph','日本語')])
        archive_job_cache('job_a',self.now+1800,self.KEY,self.db,self.store)
        file=job_archive_path('job_a',self.store)
        self.assertTrue(file.exists())
        self.db.unlink()
        self.assertEqual(purge_job_cache('job_a',self.db,self.store),0)
        self.assertFalse(file.exists())

    def test_guest_retention_deadline_cannot_be_extended_by_archive(self):
        from job_cache_archive import archive_expiry_for_claim
        future=__import__('datetime').datetime.fromtimestamp(self.now+1500, __import__('datetime').timezone.utc).isoformat()
        job={'id':'guest','owner_type':'public','public_expires_at':future}
        self.assertEqual(archive_expiry_for_claim(job,self.now),self.now+1500)
        expired={'id':'guest','owner_type':'public','public_expires_at':__import__('datetime').datetime.fromtimestamp(self.now-1,__import__('datetime').timezone.utc).isoformat()}
        self.assertIsNone(archive_expiry_for_claim(expired,self.now))
        self.assertIsNone(archive_expiry_for_claim({'owner_type':'public'},self.now))
        authenticated={'id':'user','owner_type':'firebase','created_at':__import__('datetime').datetime.fromtimestamp(self.now-3600,__import__('datetime').timezone.utc).isoformat()}
        self.assertEqual(archive_expiry_for_claim(authenticated,self.now),self.now-3600+604800)
        self.assertIsNone(archive_expiry_for_claim({'id':'user','owner_type':'firebase'},self.now))

    def test_sweeper_removes_abandoned_encrypted_temp_files(self):
        self.store.mkdir(mode=0o700)
        old=self.store/".pdftr-cache-abandoned"
        new=self.store/".pdftr-cache-in-flight"
        old.write_bytes(b"encrypted-ciphertext-not-plain")
        new.write_bytes(b"encrypted-ciphertext-new")
        os.utime(old,(self.now-7200,self.now-7200))
        os.utime(new,(self.now,self.now))
        self.assertEqual(sweep_expired_archives(self.store,self.now),1)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_process_start_scrubs_stale_scoped_rows_but_not_other_engines(self):
        insert_job_rows(self.db,'job_a',[('private unfinished source','日本語A')])
        insert_job_rows(self.db,'job_b',[('private other source','日本語B')])
        with sqlite3.connect(self.db) as database:
            database.execute("INSERT INTO _translationcache (translate_engine,translate_engine_params,original_text,translation) VALUES (?,?,?,?)",
                             ('openai',json.dumps({'model':'another-user-model'}),'unrelated','関係なし'))
        self.assertEqual(scrub_stale_router_cache(self.db),2)
        self.assertEqual(row_values(self.db),[('unrelated','関係なし')])
        self.assertEqual(scrub_stale_router_cache(self.db),0)

    def test_expiration_and_cleanup(self):
        insert_job_rows(self.db,'job_a',[('secret passage','訳')])
        archive_job_cache('job_a',self.now+3,self.KEY,self.db,self.store)
        self.assertEqual(sweep_expired_archives(self.store,self.now+2),0)
        self.assertEqual(sweep_expired_archives(self.store,self.now+3),1)
        self.assertFalse(job_archive_path('job_a',self.store).exists())
        self.assertEqual(restore_job_cache('job_a',self.now+4,self.KEY,self.db,self.store),0)

    def test_key_validation_and_symlink_protection(self):
        insert_job_rows(self.db,'job_a',[('secret passage','訳')])
        with self.assertRaises(ValueError):
            archive_job_cache('job_a',self.now+5,'too-short',self.db,self.store)
        with self.assertRaises(ValueError):
            archive_job_cache('../traversal',self.now+5,self.KEY,self.db,self.store)
        with self.assertRaises(ValueError):
            archive_job_cache('job_a',self.now-1,self.KEY,self.db,self.store)
        outside=self.path/'outside'
        outside.mkdir()
        self.store.symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError):
            archive_job_cache('job_a',self.now+5,self.KEY,self.db,self.store)

if __name__=='__main__':
    unittest.main()
