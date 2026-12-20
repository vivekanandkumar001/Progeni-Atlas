'use client';

/**
 * Dev harness for the Phase 2 realtime agent skeleton.
 *
 * Not linked from the product UI. Connect the mic, watch PCM frames flow to
 * the agent over WebSocket, hear the echo, and verify reconnect/resume by
 * pulling the network cable (or stopping the server) mid-session.
 */

import { useCallback, useState, type CSSProperties } from 'react';

import { useAgentSocket } from '@/lib/interview/hooks/useAgentSocket';

const box: CSSProperties = {
  border: '1px solid #d0d5dd',
  borderRadius: 8,
  padding: 12,
  marginBottom: 12,
};
const label: CSSProperties = { display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 4 };
const input: CSSProperties = { width: '100%', padding: 8, border: '1px solid #d0d5dd', borderRadius: 6 };
const button: CSSProperties = { padding: '8px 16px', borderRadius: 6, border: '1px solid #344054', background: '#101828', color: '#fff', cursor: 'pointer', marginRight: 8 };

export default function AgentTestPage() {
  const [sessionId, setSessionId] = useState('dev-session');
  const [manualWsUrl, setManualWsUrl] = useState('ws://127.0.0.1:8001');
  const [manualToken, setManualToken] = useState('');
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [question, setQuestion] = useState('Tell me about a system you designed and the trade-offs you made.');

  const manual = manualToken.trim().length > 0;
  const { status, stats, error, transcript, agentState, turnMetrics, connect, disconnect, startTurn } = useAgentSocket(
    sessionId || null,
    manual
      ? { getToken: async () => ({ token: manualToken.trim(), ws_url: manualWsUrl.trim() }) }
      : {},
  );

  const handleConnect = useCallback(async () => {
    setLocalError(null);
    try {
      const mic = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      setStream(mic);
      await connect(mic);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Could not open the microphone');
    }
  }, [connect]);

  const handleDisconnect = useCallback(async () => {
    await disconnect();
    stream?.getTracks().forEach((track) => track.stop());
    setStream(null);
  }, [disconnect, stream]);

  return (
    <main style={{ maxWidth: 760, margin: '40px auto', padding: 24, fontFamily: 'system-ui, sans-serif' }}>
      <h1 style={{ fontSize: 22, marginBottom: 4 }}>Realtime Agent Harness (Phase 2)</h1>
      <p style={{ color: '#475467', marginBottom: 20 }}>
        PCM16 16 kHz over WebSocket. Start the agent with
        {' '}<code>uvicorn agent_runtime.main:app --port 8001</code>{' '}
        and set <code>AGENT_AUDIO_TOKEN_SECRET</code> (or <code>AGENT_ALLOW_INSECURE=true</code> for local only).
        Local dev without Mongo: set <code>AGENT_FORCE_MEMORY=true</code>.
      </p>

      <div style={box}>
        <label style={label}>Interview session id</label>
        <input style={input} value={sessionId} onChange={(e) => setSessionId(e.target.value)} />
        <div style={{ height: 12 }} />
        <label style={label}>WS origin override (manual token mode)</label>
        <input style={input} value={manualWsUrl} onChange={(e) => setManualWsUrl(e.target.value)} />
        <div style={{ height: 12 }} />
        <label style={label}>Audio token (leave empty to fetch from Flask /audio-token)</label>
        <input style={input} value={manualToken} onChange={(e) => setManualToken(e.target.value)} placeholder="paste a dev token" />
      </div>

      <div style={{ marginBottom: 16 }}>
        <button style={button} onClick={() => void handleConnect()} disabled={status === 'connected' || status === 'connecting'}>
          Connect mic
        </button>
        <button style={{ ...button, background: '#fff', color: '#101828' }} onClick={() => void handleDisconnect()}>
          Disconnect
        </button>
        <button
          style={{ ...button, background: '#067647' }}
          onClick={() => startTurn(`dev-q-${Date.now()}`, question)}
          disabled={status !== 'connected'}
        >
          Start turn
        </button>
      </div>

      <div style={box}>
        <label style={label}>Question to speak into the voice loop</label>
        <input style={input} value={question} onChange={(e) => setQuestion(e.target.value)} />
      </div>

      <div style={box}>
        <div><strong>Agent state:</strong> {agentState}</div>
        <div><strong>Partial:</strong> {transcript.partial || '—'}</div>
        <div><strong>Final:</strong> {transcript.final || '—'}</div>
        <div><strong>Turn metrics:</strong> {turnMetrics ? JSON.stringify(turnMetrics) : '—'}</div>
      </div>

      <div style={box}>
        <div><strong>Status:</strong> {status}</div>
        <div><strong>Error:</strong> {error || localError || 'none'}</div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, marginTop: 8, fontSize: 13 }}>
          <div>sent: {stats.framesSent}</div>
          <div>received: {stats.framesReceived}</div>
          <div>played: {stats.framesPlayed}</div>
          <div>ack: {stats.lastAck}</div>
          <div>duplicates: {stats.duplicates}</div>
          <div>gaps: {stats.gaps}</div>
          <div>underruns: {stats.underruns}</div>
        </div>
      </div>

      <p style={{ color: '#475467', fontSize: 13 }}>
        Resume test: connect, speak, stop the agent process, restart it, and watch the hook reconnect with the
        stored resume token and last playback ack.
      </p>
    </main>
  );
}
