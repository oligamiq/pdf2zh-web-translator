import { jobStatusLabel } from '../jobLifecycle';
import { jobAttemptNumber } from '../progressAttempt';
import { createSignal, onMount, Show, onCleanup, createEffect } from 'solid-js';
import { useParams, A } from '@solidjs/router';
import { getJob, downloadJob, getJobAttempts, getPdfUrl } from '../api';
import LogViewer from '../components/LogViewer';
import { authReady, currentUser } from '../authState';
import './JobDetail.css';

export default function JobDetail() {
  const params = useParams();
  const [job, setJob] = createSignal<any>(null);
  const [attempts, setAttempts] = createSignal<any[]>([]);
  const [error, setError] = createSignal("");
  const [downloading, setDownloading] = createSignal(false);

  const fetchJob = async () => {
    try {
      const [data, attemptsData] = await Promise.all([
        getJob(params.id!),
        getJobAttempts(params.id!)
      ]);
      setJob(data);
      setAttempts(attemptsData || []);
    } catch (err: any) {
      setError(err.message);
    }
  };

  createEffect(() => {
    if (!authReady()) return;
    if (currentUser()) {} else {}
    fetchJob();
  });

  onMount(() => {
    const interval = setInterval(() => {
      if (!authReady()) return;
      const currentStatus = job()?.status;
      if (currentStatus === 'queued' || currentStatus === 'running') {
        fetchJob();
      }
    }, 5000);
    onCleanup(() => clearInterval(interval));
  });

  const handleDownload = async () => {
    setDownloading(true);
    try {
      const resp = await downloadJob(job().id);
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `translated_${job().id}.zip`;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (e: any) {
      alert("ダウンロードに失敗しました: " + e.message);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div class="container job-detail-layout" style="display: flex; flex-direction: column; height: 100vh; min-height: 0;">
      <div class="header" style="flex-shrink: 0;">
        <h1 style="margin: 0;">詳細</h1>
        <div style="display: flex; gap: 12px;">
          <A href="/" class="btn" style="background: transparent; border: 1px solid var(--border); color: var(--text);">← 戻る</A>
        </div>
      </div>

      {error() && <div class="panel" style="background: rgba(239, 68, 68, 0.1); border-left: 4px solid var(--danger);">{error()}</div>}

      <Show when={job()} fallback={<p>{!authReady() ? "サインイン確認中..." : "詳細を読み込み中..."}</p>}>
        <div class="panel" style="flex-shrink: 0;">
          <div class="job-summary-grid" data-testid="job-summary">
            <div class="job-summary-item">
              <div style="color: var(--text-muted); font-size: 0.875rem;">ファイル名</div>
              <div class="job-summary-filename" data-testid="job-summary-filename" title={job().original_filename}>{job().original_filename}</div>
            </div>
            <div class="job-summary-status" data-testid="job-summary-status">
              <div style="color: var(--text-muted); font-size: 0.875rem;">ステータス</div>
              <div style="font-weight: 500;">
                {jobStatusLabel(job().status)}
              </div>
              <Show when={job().status === 'running' && job().progress_percent !== undefined && job().progress_percent !== null}>
                <div style="margin-top: 8px; width: 100%; max-width: 200px; background: rgba(255,255,255,0.1); height: 8px; border-radius: 4px; overflow: hidden;">
                  <div style={`width: ${Math.max(0, Math.min(100, Math.round(job().progress_percent ?? 0)))}%; background: #60a5fa; height: 100%; transition: width 0.3s;`} />
                </div>
                <div style="font-size: 12px; color: var(--text-muted); margin-top: 4px;">
                  {Math.max(0, Math.min(100, Math.round(job().progress_percent ?? 0)))}%
                  <Show when={jobAttemptNumber(job().execution_metadata)}>
                    {(attempt) => <span> · 試行{attempt()}回目</span>}
                  </Show>
                  <Show when={job().active_provider_name}>
                    <span> · {job().active_provider_name}</span>
                  </Show>
                  <Show when={job().progress_phase}> · {job().progress_phase}</Show>
                </div>
                <Show when={job().progress_message}>
                  <div style="font-size: 11px; color: var(--text-muted); margin-top: 2px;">{job().progress_message}</div>
                </Show>
              </Show>
            </div>
            
            <div class="job-summary-status">
              <Show when={job().status === 'completed' || job().status === 'succeeded'}>
                <div style="display: flex; gap: 8px; margin-top: 18px; flex-wrap: wrap;">
                  <a class="btn" href={getPdfUrl(job(), 'translated')} target="_blank" rel="external noopener noreferrer" referrerpolicy="no-referrer">翻訳PDF 表示</a>
                  <a class="btn" href={getPdfUrl(job(), 'bilingual')} target="_blank" rel="external noopener noreferrer" referrerpolicy="no-referrer">対訳PDF 表示</a>
                  <a class="btn" style="background: transparent; border: 1px solid var(--border); color: var(--text);" href={getPdfUrl(job(), 'translated', true)} rel="external noopener noreferrer" referrerpolicy="no-referrer">翻訳PDF 保存</a>
                  <a class="btn" style="background: transparent; border: 1px solid var(--border); color: var(--text);" href={getPdfUrl(job(), 'bilingual', true)} rel="external noopener noreferrer" referrerpolicy="no-referrer">対訳PDF 保存</a>
                  <button class="btn" onClick={handleDownload} disabled={downloading()} style="background: transparent; border: 1px solid var(--border); color: var(--text);">
                    {downloading() ? '処理中...' : 'ZIPで一括保存'}
                  </button>
                </div>
              </Show>
            </div>
          </div>
          
          <Show when={job().status === 'failed' && job().error_message}>
            <div style="margin-top: 16px; color: var(--danger);">
              <div style="color: var(--text-muted); font-size: 0.875rem;">エラーメッセージ</div>
              <div style="font-weight: 500;">{job().error_message}</div>
            </div>
          </Show>
        </div>

        <Show when={attempts() && attempts().length > 0}>
          <div class="panel" style="flex-shrink: 0; margin-top: 16px;">
            <h2 style="margin-top: 0; margin-bottom: 12px; font-size: 1rem; color: var(--text);">APIルーティング</h2>
            <div style="display: flex; flex-direction: column; gap: 8px;">
              {attempts().map((stat: any) => (
                <div style={`padding: 12px; border-radius: 6px; background: rgba(0,0,0,0.2); border-left: 4px solid ${
                  (stat.total_requests === 0 && stat.status !== 'failed') ? 'var(--border)' : (stat.success_count > 0 ? 'var(--success)' : 'var(--danger)')
                }`}>
                  <div style="display: flex; justify-content: space-between; margin-bottom: 4px;">
                    <strong style="color: var(--text);">{stat.display_name} ({stat.model})</strong>
                  </div>
                  <Show when={stat.total_requests > 0 || stat.status === 'failed'} fallback={<div style="font-size: 0.875rem; color: var(--text-muted);">未使用</div>}>
                    <div style="display: flex; flex-direction: column; gap: 2px; font-size: 0.875rem; color: var(--text-muted);">
                      <Show when={stat.total_requests > 0}>
                        <div>リクエスト数: {stat.total_requests}</div>
                      </Show>
                      <Show when={stat.success_count > 0}>
                        <div style="color: var(--success);">成功: {stat.success_count}</div>
                      </Show>
                      <Show when={stat.failure_count > 0}>
                        <div style="color: var(--danger);">失敗: {stat.failure_count}</div>
                      </Show>
                      <Show when={stat.rate_limit_count > 0}>
                        <div style="color: var(--accent);">レートリミット(429): {stat.rate_limit_count}</div>
                      </Show>
                      <Show when={stat.last_http_status}>
                        <div style="color: var(--danger); font-size: 0.75rem; font-family: monospace;">
                          HTTPステータス: <span class="provider-http-status">HTTP {stat.last_http_status}</span>
                        </div>
                      </Show>
                      <Show when={stat.last_error}>
                        <div style="color: var(--danger); font-size: 0.75rem; font-family: monospace;">
                          エラー: {stat.last_error}
                        </div>
                      </Show>
                      <Show when={stat.total_requests === 0 && stat.status === 'failed'}>
                        <div style="color: var(--danger);">初期化エラー: {stat.error_message || 'Connection failed'}</div>
                      </Show>
                    </div>
                  </Show>
                </div>
              ))}
            </div>
          </div>
        </Show>
        
        <LogViewer jobId={params.id!} status={job().status} />
      </Show>
    </div>
  );
}
