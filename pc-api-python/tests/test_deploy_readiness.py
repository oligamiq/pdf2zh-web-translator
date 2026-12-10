"""Release scripts must outwait Docker's real PC start period and rebind sidecars."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[2]
SCRIPTS=(
    ROOT/'release-failclosed-ledger'/'redeploy.sh',
    ROOT/'release-gateway503-origin'/'redeploy.sh',
)

class ReleaseReadinessTests(unittest.TestCase):
    def test_production_pc_ready_window_exceeds_docker_health_start_grace(self):
        # Actual production healthcheck: start_period 30s, interval 15s, retries 4.
        # 180s allows cold imports / existing host swap pressure without false rollback.
        for file in SCRIPTS:
            with self.subTest(file=file):
                content=file.read_text()
                match=re.search(r'for i in \$\(seq 1 (\d+)\); do',content)
                self.assertIsNotNone(match)
                delay=re.search(r'^\s*sleep (\d+)\s*$',content,re.M)
                self.assertIsNotNone(delay)
                self.assertGreaterEqual(int(match.group(1))*int(delay.group(1)), 120)

    def test_restart_sidecar_after_pc_and_rollback_coupled(self):
        for file in SCRIPTS:
            with self.subTest(file=file):
                content=file.read_text()
                self.assertRegex(content, r'(?s)up -d --no-build --no-deps --force-recreate pc-api\n.*up -d --no-build --no-deps --force-recreate pc-api-port-forward')
                self.assertIn('x.get("ok") is True',content)
                self.assertIn('x.get("status")=="ok"',content)

if __name__ == '__main__': unittest.main()
