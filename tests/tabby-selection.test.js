'use strict'

const assert = require('node:assert/strict')
const test = require('node:test')
const { attachLinks } = require('../tabby-yanzi-links/links')

function fixture (t, enabled = true) {
    const previous = global.MouseEvent
    global.MouseEvent = class { constructor (type, props) { Object.assign(this, props, { type }) } }
    t.after(() => { global.MouseEvent = previous })
    const handlers = {}
    const text = ['file', 'text', '', '', '', '', '› Draft', '', '', '  arrows/hjkl move · v mark', ' yanzi PREVIEW · OUTPUT   F6 Insert']
    const buffer = {
        type: 'alternate', viewportY: 0, getLine: y => ({
            translateToString: (_, start, end) => text[y].slice(start, end),
            getCell: () => undefined,
        }),
    }
    const reports = []
    let selected = false
    const term = {
        cols: 80, rows: text.length, buffer: { active: buffer },
        element: {
            addEventListener: (name, fn) => { handlers[name] = fn },
            removeEventListener: name => { delete handlers[name] },
            querySelector: () => null,
        },
        focus () {},
        hasSelection: () => selected,
        clearSelection: () => { selected = false },
        _core: {
            screenElement: {},
            coreMouseService: {
                activeEncoding: 'SGR', activeProtocol: 'DRAG',
                triggerMouseEvent: event => reports.push(event.action),
            },
            _selectionService: {
                shouldForceSelection: e => e.shiftKey,
                handleMouseDown: () => { selected = false },
            },
            _mouseService: { getMouseReportCoords: e => ({ col: e.clientX, row: e.clientY }) },
        },
    }
    t.after(attachLinks(term, () => assert.fail('unexpected browser launch'), enabled))
    const send = (name, options = {}) => {
        let stopped = false
        handlers[name]({
            isTrusted: true, detail: 1, button: 0, clientX: 1, clientY: 0,
            preventDefault () {}, stopImmediatePropagation () { stopped = true }, ...options,
        })
        return stopped
    }
    return { term, reports, text, send, select () { selected = true } }
}

test('plain drag is local, Escape clears locally, click is forwarded once', t => {
    const f = fixture(t)
    assert.ok(f.send('mousedown'))
    f.select()
    f.send('mousemove', { clientX: 11 })
    f.send('mouseup', { clientX: 11 })
    assert.deepEqual(f.reports, [])
    assert.ok(f.send('keydown', { key: 'Escape' }))
    assert.ok(!f.term.hasSelection())
    assert.ok(!f.send('keydown', { key: 'Escape' }))
    f.send('mousedown')
    f.send('mouseup')
    assert.deepEqual(f.reports, [1, 0])
})

test('cancelled gestures, selection and stale cells never open targets', t => {
    const f = fixture(t)
    for (const cancel of ['wheel', 'blur', 'keydown', 'mousemove']) {
        f.send('mousedown')
        f.send(cancel, { clientX: 21 })
        f.send('mouseup')
    }
    f.send('mousedown')
    f.text[0] = 'new'
    f.send('mouseup')
    f.send('mousedown')
    f.select()
    f.send('mouseup')
    assert.deepEqual(f.reports, [])
})

test('Visual, split Side, composer, non-Preview and incompatible clients are untouched', t => {
    const f = fixture(t)
    for (const opt of [{ clientY: 6 }, { shiftKey: true }, { ctrlKey: true }, { isTrusted: false }]) {
        assert.ok(!f.send('mousedown', opt))
    }
    f.text[10] += '│ Side'
    assert.ok(!f.send('mousedown', { clientX: 56 }))
    f.text[9] = '  arrows/hjkl move · o swap · esc clear'
    assert.ok(!f.send('mousedown'))
    f.text[9] = '  arrows/hjkl move · v mark'
    f.text[10] = ' yanzi INSERT   F6 Preview'
    assert.ok(!f.send('mousedown'))
    f.text[10] = ' yanzi PREVIEW · OUTPUT  F6 Insert'
    delete f.term._core._selectionService
    assert.ok(!f.send('mousedown'))
})

test('default plugin leaves ordinary Output selection native', t => {
    const f = fixture(t, false)
    assert.ok(!f.send('mousedown'))
    assert.ok(!f.send('mouseup'))
    assert.deepEqual(f.reports, [])
})
