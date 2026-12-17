import { StrictMode, useEffect, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';

type Decision = {
  filename: string;
  container: string;
  video_codec: string;
  metadata_source: 'inspected' | 'declared';
  ruleset: string;
  status: 'ready' | 'needs_review';
  reasons: string[];
};

type Sample = { key: string; filename: string; format: string };
type Config = { mode: 'samples' | 'local'; max_upload_bytes: number; samples: Sample[] };
type Result = { decision: Decision; id: string; reopened: boolean };

const idPattern = '[1-9][0-9]{0,18}';
const isAssetId = (value: string) => new RegExp('^' + idPattern + '$').test(value);
const initialId = new URLSearchParams(window.location.search).get('result');

async function readJson<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null) {
    throw new Error(payload?.error ?? 'Could not load the result. Try again.');
  }
  return payload as T;
}

function message(error: unknown) {
  return error instanceof TypeError
    ? 'Could not reach the validator. Check the connection and try again.'
    : (error instanceof Error ? error.message : 'Something went wrong. Try again.');
}

function DecisionCard({ decision, id, reopened }: Result) {
  const ready = decision.status === 'ready';
  return (
    <>
      <div className="decision-heading">
        <p className={ready ? 'badge ready' : 'badge review'}>
          {ready ? 'Ready' : 'Needs review'}
        </p>
        <span className="record-id">Result #{id}</span>
      </div>
      <h3 className="filename">{decision.filename}</h3>
      {decision.reasons.length > 0 ? (
        <ul className="reasons">
          {decision.reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      ) : ready && (
        <p className="decision-reason">Recorded as Ready under {decision.ruleset}.</p>
      )}
      <dl className="metadata">
        <div><dt>Container</dt><dd>{decision.container.toUpperCase()}</dd></div>
        <div><dt>Video codec</dt><dd>{decision.video_codec === 'h264' ? 'H.264' : decision.video_codec}</dd></div>
        <div><dt>Metadata source</dt><dd>{decision.metadata_source}</dd></div>
        <div><dt>Policy version</dt><dd>{decision.ruleset}</dd></div>
      </dl>
      <div className="result-links">
        {reopened && <span>Reopened from storage</span>}
        <a href={'/?result=' + encodeURIComponent(id)}>Open saved result</a>
      </div>
    </>
  );
}

function App() {
  const [config, setConfig] = useState<Config>();
  const [configError, setConfigError] = useState('');
  const [file, setFile] = useState<File>();
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(initialId !== null ? 'Opening saved result…' : '');
  const [lookupId, setLookupId] = useState(initialId !== null && isAssetId(initialId) ? initialId : '');

  useEffect(() => {
    const request = new AbortController();
    const options = { signal: request.signal };

    fetch('/app-config', options)
      .then(readJson<Config>)
      .then(setConfig)
      .catch((failure: unknown) => {
        if (!request.signal.aborted) setConfigError(message(failure));
      });

    if (initialId !== null) {
      if (!isAssetId(initialId)) {
        setError('Enter a valid result ID.');
        setBusy('');
      } else {
        fetch('/assets/' + initialId, options)
          .then(readJson<Decision>)
          .then((decision) => setResult({ decision, id: initialId, reopened: true }))
          .catch((failure: unknown) => {
            if (!request.signal.aborted) setError(message(failure));
          })
          .finally(() => {
            if (!request.signal.aborted) setBusy('');
          });
      }
    }
    return () => request.abort();
  }, []);

  async function inspect(path: string, body?: FormData) {
    if (busy) return;
    setResult(undefined);
    setError('');
    setBusy('Inspecting video…');
    try {
      const response = await fetch(path, { method: 'POST', body });
      const decision = await readJson<Decision>(response);
      const id = response.headers.get('Location')?.split('/').pop();
      if (!id || !isAssetId(id)) throw new Error('The validator did not return a saved result ID.');
      setLookupId(id);
      setResult({ decision, id, reopened: false });
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy('');
      // A new inspection supersedes the link used to open the previous result.
      if (window.location.search) window.history.replaceState(null, '', '/');
    }
  }

  function inspectUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !config) return;
    if (file.size >= config.max_upload_bytes) {
      setResult(undefined);
      setError('Choose a smaller file. The upload limit is 25 MiB including form data.');
      return;
    }
    const body = new FormData();
    body.append('file', file);
    void inspect('/assets/inspect', body);
  }

  return (
    <>
      <header className="top-bar">
        <div className="shell bar-content">
          <a className="brand" href="/">
            <span className="film-mark" aria-hidden="true" /> Media Intake Validator
          </a>
          {config && <span className="mode">{config.mode === 'samples' ? 'Sample demo' : 'Local workspace'}</span>}
        </div>
      </header>
      <main className="shell">
        <div className="page-heading">
          <h1>Validate a video clip</h1>
          <p>Check the detected container and codec against the web delivery policy.</p>
        </div>
        <div className="workspace">
          <section className="panel intake" aria-labelledby="intake-heading">
            <h2 id="intake-heading">{config?.mode === 'samples' ? 'Inspect a sample' : 'Inspect a clip'}</h2>
            {configError && <p className="error" role="alert">{configError} <a href="">Reload</a></p>}
            {!config && !configError && <p className="secondary" role="status">Loading validator…</p>}
            {config?.mode === 'samples' && (
              <>
                <p className="secondary">Choose a synthetic clip to run through the validator.</p>
                <div className="sample-options">
                  {config.samples.map((sample) => (
                    <button
                      className={'sample-option ' + sample.key}
                      disabled={Boolean(busy)}
                      key={sample.key}
                      type="button"
                      onClick={() => void inspect('/demo/samples/' + encodeURIComponent(sample.key))}
                    >
                      <span className="sample-swatch" aria-hidden="true" />
                      <span className="sample-name">
                        <strong>{sample.filename}</strong>
                        <span>{sample.format}</span>
                      </span>
                      <span className="sample-action" aria-hidden="true">Inspect <span>→</span></span>
                    </button>
                  ))}
                </div>
              </>
            )}
            {config?.mode === 'local' && (
              <form className="upload-form" onSubmit={inspectUpload}>
                <label htmlFor="clip">Video file</label>
                <input
                  id="clip"
                  type="file"
                  accept=".mp4,.mov,video/mp4,video/quicktime"
                  required
                  disabled={Boolean(busy)}
                  aria-describedby="file-limit"
                  onChange={(event) => setFile(event.currentTarget.files?.[0])}
                />
                <p className="secondary" id="file-limit">MP4 or MOV · 25 MiB request limit</p>
                <button className="primary" disabled={!file || Boolean(busy)} type="submit">Inspect clip</button>
              </form>
            )}
            <form className="lookup" action="/" method="get">
              <label htmlFor="result-id">Reopen a saved result</label>
              <div className="lookup-fields">
                <input
                  id="result-id"
                  name="result"
                  inputMode="numeric"
                  type="text"
                  pattern={idPattern}
                  maxLength={19}
                  placeholder="Result ID"
                  required
                  value={lookupId}
                  onChange={(event) => setLookupId(event.currentTarget.value)}
                />
                <button className="outline" disabled={Boolean(busy)} type="submit">Open</button>
              </div>
            </form>
          </section>

          <section className="panel results" aria-labelledby="result-heading" aria-busy={Boolean(busy)}>
            <h2 id="result-heading">Intake decision</h2>
            <div aria-live="polite" aria-atomic="true">
              {busy && <p className="empty-state" role="status">{busy}</p>}
              {error && <p className="error" role="alert">{error}</p>}
              {result && <DecisionCard {...result} />}
              {!busy && !error && !result && (
                <p className="empty-state">Inspect a clip or reopen a saved result to see its decision.</p>
              )}
            </div>
          </section>
        </div>
        <p className="policy-note">
          <strong>Current web delivery policy</strong> · MP4 container, H.264 video
        </p>
      </main>
    </>
  );
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
