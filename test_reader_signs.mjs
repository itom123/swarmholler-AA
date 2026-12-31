import { mock, test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

registerHooks({
  resolve: (specifier, context, next) => (specifier === '../js/icons.js' ? { url: 'fake:icons', shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url === 'fake:icons' ? { format: 'module', source: 'export const nameIt = () => {}', shortCircuit: true } : next(url, context)),
})
const { twoPresses } = await import('./babel/reader/signs.js')

function pressed(act) {
  const told = []
  const button = new EventTarget()
  const send = (name, more = {}) => {
    const event = new Event(name, { cancelable: true })
    for (const [key, value] of Object.entries(more)) Object.defineProperty(event, key, { value })
    button.dispatchEvent(event)
  }
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    twoPresses(button, { press: () => told.push('press'), open: () => told.push('open') })
    act(send, (ms) => mock.timers.tick(ms))
  } finally { mock.timers.reset() }
  return told
}

test('a tap presses, and a hold opens the settings once', () => {
  assert.deepEqual(pressed((send) => { send('pointerdown', { timeStamp: 0 }); send('pointerup', { timeStamp: 80 }); send('click', { detail: 1 }) }), ['press'])
  assert.deepEqual(pressed((send, pass) => { send('pointerdown', { timeStamp: 0 }); pass(600); send('contextmenu'); send('pointerup', { timeStamp: 700 }); send('click', { detail: 1 }) }), ['open'])
})

test('a hold on a busy page is no tap, although the timer was late', () => {
  assert.deepEqual(pressed((send) => { send('pointerdown', { timeStamp: 0 }); send('pointerup', { timeStamp: 700 }); send('click', { detail: 1 }) }), ['open'])
})

test('a pointer that left the sign holds nothing', () => {
  assert.deepEqual(pressed((send, pass) => { send('pointerdown', { timeStamp: 0 }); send('pointerleave', { timeStamp: 100 }); pass(900); send('pointerup', { timeStamp: 900 }) }), [])
  assert.deepEqual(pressed((send, pass) => { send('pointerdown', { timeStamp: 0 }); send('pointercancel', { timeStamp: 100 }); pass(900) }), [])
})

test('a right-click opens the settings, and the keyboard presses after it', () => {
  assert.deepEqual(pressed((send) => { send('pointerdown', { timeStamp: 0 }); send('pointerup', { timeStamp: 60 }); send('contextmenu'); send('click', { detail: 0 }) }), ['open', 'press'])
})
