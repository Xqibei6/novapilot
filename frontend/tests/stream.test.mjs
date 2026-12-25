import assert from 'node:assert/strict';
import { test } from 'node:test';
import { streamChat } from '../src/api/client.ts';

function reply(t, text) {
  const bytes = new TextEncoder().encode(text);
  t.mock.method(globalThis, 'fetch', async () => new Response(new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  })));
}

test('SSE preserves UTF-8 across byte boundaries and matches tool IDs', async (t) => {
  const events = [
    ['session', { conversation_id: 's' }],
    ['tool_start', { call_id: 'a', tool_name: 'weather' }],
    ['tool_end', { call_id: 'a', status: 'error' }],
    ['token', { content: '你好' }],
    ['artifacts', { artifacts: [], sources: [] }],
    ['done', { message_id: 'm' }],
  ];
  reply(t, events.map(([kind, data]) => 'event: ' + kind + '\r\ndata: ' + JSON.stringify(data)).join('\r\n\r\n'));
  const result = [];
  await streamChat({}, {
    onSession: e => result.push(e.conversation_id),
    onToolStart: e => result.push(e.call_id, e.status),
    onToolEnd: e => result.push(e.call_id, e.status),
    onToken: text => result.push(text),
    onArtifacts: e => result.push(e.sources.length),
    onDone: e => result.push(e.message_id),
  });
  assert.deepEqual(result, ['s', 'a', 'running', 'a', 'error', '你好', 0, 'm']);
});

test('unexpected end does not leave the message streaming', async (t) => {
  reply(t, 'event: token\ndata: {"content":"正文"}\n\n');
  await assert.rejects(streamChat({}, {}), /中断/);
});

test('validation failures display the field and message', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    detail: [{ loc: ['body', 'query'], msg: 'too long' }],
  }, { status: 422 }));
  let message;
  await streamChat({}, { onError: e => { message = e; } });
  assert.equal(message, 'query too long');
});
