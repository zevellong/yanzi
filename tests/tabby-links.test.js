'use strict'

const assert = require('node:assert/strict')
const test = require('node:test')
const { attachLinks, webURL } = require('../tabby-yanzi-links/links')

function fixture (localSelection = false, workspaceOnly = false) {
    const handlers = new Map()
    const opened = []
    const link = { uri: 'https://example.org/a?q=one&n=2' }
    const element = {
        addEventListener: (name, handler, capture) => {
            assert.equal(capture, true)
            handlers.set(name, handler)
        },
        removeEventListener: name => handlers.delete(name),
        querySelector: () => ({ getBoundingClientRect: () => ({ left: 5, top: 5, width: 800, height: 40 }) }),
    }
    const row = {
        getCell: x => x === 2 ? {
            extended: { urlId: 7 }, getChars: () => 'S', getBgColor: () => 220, isBold: () => true,
        } : undefined,
        translateToString: () => 'yanzi F · 输入字母 · Esc 取消',
    }
    const buffer = { type: 'alternate', viewportY: 3, getLine: i => i === 3 ? row : undefined }
    const term = {
        cols: 80, rows: 2, element, buffer: { active: buffer },
        _core: { _oscLinkService: { getLinkData: id => id === 7 && link } },
    }
    const detach = attachLinks(term, url => opened.push(url), localSelection, workspaceOnly)
    function send (name, options = {}) {
        let stopped = false
        handlers.get(name)?.({
            isTrusted: true, button: 0, clientX: 27, clientY: 7, preventDefault () {},
            stopImmediatePropagation () { stopped = true }, ...options,
        })
        return stopped
    }
    return { send, opened, detach, link, buffer, term }
}

test('one local open, including Ctrl+left; no bubbling into Tabby clipboard or tmux', () => {
    for (const ctrlKey of [false, true]) {
        const { send, opened, link, detach } = fixture()
        for (const detail of [1, 2, 3]) {
            assert.ok(send('mousedown', { ctrlKey, detail }))
            assert.ok(send('mouseup', { ctrlKey, detail }))
        }
        assert.deepEqual(opened, [link.uri])
        detach()
        assert.ok(!send('mousedown'))
    }
})

test('right button, nonlinks, forged events, drag and changed target never activate', () => {
    const { send, opened, link, buffer } = fixture()
    for (const options of [{ button: 2 }, { clientX: 10 }, { isTrusted: false }, { shiftKey: true }]) {
        assert.ok(!send('mousedown', options))
        assert.ok(!send('mouseup', options))
    }
    send('mousedown')
    send('mouseup', { clientY: 21 })
    send('mousedown')
    link.uri = 'https://example.org/changed'
    send('mouseup')
    buffer.type = 'normal'
    assert.ok(!send('mousedown'))
    assert.deepEqual(opened, [])
})

test('keyboard open requires a trusted local F and a visible linked marker', () => {
    const { send, opened, link, buffer } = fixture()
    send('keydown', { key: 's' })
    for (const options of [{ key: 'f' }, { key: 'F', isTrusted: false }, { key: 'F', isComposing: true }, { key: 'F', ctrlKey: true }]) {
        send('keydown', options)
        send('keydown', { key: 's' })
    }
    send('keydown', { key: 'F' })
    send('keydown', { key: 's', isTrusted: false })
    send('blur')
    send('keydown', { key: 's' })
    assert.deepEqual(opened, [])
    const row = buffer.getLine(buffer.viewportY)
    const original = row.getCell
    row.getCell = x => x === 3 ? {
        extended: { urlId: 7 }, getChars: () => 'W', getBgColor: () => 0, isBold: () => false,
    } : original(x)
    send('keydown', { key: 'F', shiftKey: true })
    send('wheel')
    assert.ok(!send('keydown', { key: 's' }))
    send('keydown', { key: 's', repeat: true })
    assert.deepEqual(opened, [link.uri])
})

test('only the current V2 marker and its exact remapped trigger authorize a label', () => {
    const { send, opened, link, buffer } = fixture()
    const row = buffer.getLine(buffer.viewportY)
    for (const marker of ['', 'yanzi f ·', 'yanzi F · [f,F8] Type letters']) {
        row.translateToString = () => marker
        for (const key of ['F', 's']) send('keydown', { key })
    }
    assert.deepEqual(opened, [])
    for (const key of ['f', 's', 'F8', 'Shift', 'S']) send('keydown', { key })
    assert.deepEqual(opened, [link.uri, link.uri])
})

test('prefix spans both regions, resets on wheel and rejects duplicate labels', () => {
    const { send, opened, link, buffer } = fixture()
    const row = buffer.getLine(buffer.viewportY)
    const cell = row.getCell(2)
    const side = {
        translateToString: () => '',
        getCell: x => x === 49 || x === 50 ? { ...cell, getChars: () => x === 49 ? 'A' : 'D' } : undefined,
    }
    buffer.getLine = i => i === buffer.viewportY ? row : side
    for (const key of ['F', 'a', 'd', 'F', 'a']) send('keydown', { key })
    send('wheel')
    send('keydown', { key: 's' })
    assert.deepEqual(opened, [link.uri, link.uri])
    side.getCell = x => x === 49 ? cell : undefined
    for (const key of ['F', 's']) send('keydown', { key })
    assert.equal(opened.length, 2)
})

test('Backspace restores a single-letter web link after a file prefix', () => {
    const { send, opened, link, buffer } = fixture()
    const row = buffer.getLine(buffer.viewportY)
    const original = row.getCell
    row.getCell = x => x === 6 || x === 7 ? {
        getChars: () => 'A', getBgColor: () => 220, isBold: () => true,
    } : original(x)
    for (const key of ['F', 'a', 'Backspace', 's']) send('keydown', { key })
    assert.deepEqual(opened, [link.uri])
    for (const key of ['F', 'a', 'a']) send('keydown', { key })
    assert.deepEqual(opened, [link.uri])
})

test('bare URLs work on the first click without a hover event', () => {
    const { send, opened, buffer } = fixture()
    const text = '  https://example.org/test  '
    buffer.getLine = () => ({
        getCell: () => undefined,
        translateToString: (_, start, end) => text.slice(start, end),
    })
    assert.ok(send('mousedown'))
    assert.ok(send('mouseup'))
    assert.deepEqual(opened, ['https://example.org/test'])
})

test('never launch file handlers, credentials or arbitrary schemes', () => {
    for (const url of ['file:///a', 'file://server/test', 'data:,test', 'javascript:test', 'https://u:p@example.org', 'https://x/\n']) {
        assert.equal(webURL(url), undefined)
    }
})

test('parenthesized Codex V2EX URL, no hover, repeated clicks bypass word selection', () => {
    for (const local of [false, true]) {
        const { send, opened, buffer } = fixture(local)
        const text = ' (https://v2ex.com/t/1208528)'
        buffer.getLine = () => ({
            getCell: () => undefined,
            translateToString: (_, start, end) => text.slice(start, end),
        })
        for (const detail of [1, 2, 3]) {
            assert.ok(send('mousedown', { detail }))
            assert.ok(send('mouseup', { detail }))
        }
        assert.deepEqual(opened, ['https://v2ex.com/t/1208528'])
    }
})

test('manual ssh needs the yanzi status row; cancelled drag cannot open', () => {
    const { send, opened, buffer, link } = fixture(false, true)
    assert.ok(!send('mousedown'))
    const line = buffer.getLine
    buffer.getLine = i => line(i) ?? { translateToString: () => ' yanzi INSERT   F6 Preview' }
    assert.ok(send('mousedown'))
    send('mousemove', { clientX: 47 })
    send('mouseup')
    assert.deepEqual(opened, [])
    send('mousedown')
    send('mouseup')
    assert.deepEqual(opened, [link.uri])
})

test('only a focused Side pager gets extended Shift+Space', () => {
    const { send, buffer, term } = fixture()
    const input = []
    term.input = key => input.push(key)
    const shift = { key: ' ', shiftKey: true }
    for (const footer of [' yanzi 1 Output │ PREVIEW · SIDE  Space/Shift+Space  F', ' PREVIEW · SIDE  Space/Shift+Space']) {
        buffer.getLine = () => ({ translateToString: () => footer })
        assert.ok(send('keydown', shift))
        for (const extra of [{ shiftKey: false }, { isComposing: true }, { isTrusted: false }, { ctrlKey: true }]) {
            assert.ok(!send('keydown', { ...shift, ...extra }))
        }
    }
    for (const footer of [' yanzi INSERT │ Side  Space/Shift+Space', ' PREVIEW · SIDE  Enter Find', '']) {
        buffer.getLine = () => ({ translateToString: () => footer })
        assert.ok(!send('keydown', shift))
    }
    assert.deepEqual(input, ['\x1b[32;2u', '\x1b[32;2u'])
})
