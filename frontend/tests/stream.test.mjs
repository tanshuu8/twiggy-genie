import assert from 'node:assert/strict'
import test from 'node:test'
import { readSse } from '../src/features/chat/sse.ts'

function stream(text, byteLength = 1) {
  const bytes = new TextEncoder().encode(text)
  return new ReadableStream({
    start(controller) {
      for (let position = 0; position < bytes.length; position += byteLength) {
        controller.enqueue(bytes.slice(position, position + byteLength))
      }
      controller.close()
    },
  })
}

test('reads fragmented UTF-8 and CRLF frames, ignores keep-alives', async () => {
  const frames = [
    ': keep-alive\r\n\r\n',
    'id: 1\r\nevent: text_delta\r\ndata: {"event":"text_delta","data":{"text":"₹299, grâce"}}\r\n\r\n',
    'id: 2\nevent: message_end\ndata: {"event":"message_end","data":{"status":"complete"}}\n\n',
  ]
  const seen = []
  await readSse(stream(frames.join('')), (id, event) => seen.push([id, event]))
  assert.deepEqual(seen, [
    [1, { event: 'text_delta', data: { text: '₹299, grâce' } }],
    [2, { event: 'message_end', data: { status: 'complete' } }],
  ])
})

test('ignores incomplete and mismatched frames', async () => {
  const frames = [
    'id: 1\nevent: text_delta\ndata: {"event":"error","data":{"code":"bad"}}\n\n',
    'id: 2\nevent: message_end\ndata: {"event":"message_end","data":{"status":"complete"}}',
  ]
  const seen = []
  await readSse(stream(frames.join(''), 31), (id, event) => seen.push([id, event]))
  assert.deepEqual(seen, [])
})

test('rejects malformed framed JSON so callers can resume with the same UUID', async () => {
  const malformed = 'id: 1\nevent: text_delta\ndata: {"event":\n\n'
  await assert.rejects(readSse(stream(malformed, 6), () => {}), SyntaxError)
})
