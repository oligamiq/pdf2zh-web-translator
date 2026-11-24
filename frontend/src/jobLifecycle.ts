export function jobStatusLabel(status: string): string {
  switch (status) {
    case 'uploading': return 'アップロード中';
    case 'deleting': return '削除処理中';
    case 'deleted': return '削除済み';
    case 'queued': return '待機中';
    case 'running': return '変換中';
    case 'completed':
    case 'succeeded': return '完了';
    default: return '失敗';
  }
}

export function deletionConfirmed(status: number, body: {success?: boolean}): boolean {
  return status === 200 && body.success === true;
}
