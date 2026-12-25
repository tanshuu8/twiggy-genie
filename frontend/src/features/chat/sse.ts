import type { ChatEvent } from './protocol'

const eventNames = new Set([
  'message_start', 'tool_start', 'tool_result', 'text_delta', 'recommendations', 'cart_updated', 'cart_switch_required',
  'order_preview', 'confirmation_required', 'clarification_required', 'order_placed', 'order_status', 'error', 'message_end',
])

export async function readSse(body: ReadableStream<Uint8Array>, receive: (id: number, event: ChatEvent) => void) {
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  let buffer = ''
  try {
    while (true) {
      const result = await reader.read()
      buffer += decoder.decode(result.value, { stream: !result.done })
      let separator = /\r?\n\r?\n/.exec(buffer)
      while (separator) {
        const frame = buffer.slice(0, separator.index)
        buffer = buffer.slice(separator.index + separator[0].length)
        const rows = frame.split(/\r?\n/)
        const id = Number(rows.find(line => line.startsWith('id:'))?.slice(3).trim())
        const eventName = rows.find(line => line.startsWith('event:'))?.slice(6).trim()
        const payload = rows.filter(line => line.startsWith('data:'))
          .map(line => line.slice(5).replace(/^ /, '')).join('\n')
        if (Number.isSafeInteger(id) && id > 0 && eventName && eventNames.has(eventName) && payload) {
          const data: unknown = JSON.parse(payload)
          if (data && typeof data === 'object' && 'event' in data && data.event === eventName
            && 'data' in data && data.data && typeof data.data === 'object') receive(id, data as ChatEvent)
        }
        separator = /\r?\n\r?\n/.exec(buffer)
      }
      if (buffer.length > 1_000_000) throw new Error('The stream returned an oversized event.')
      if (result.done) break
    }
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}
