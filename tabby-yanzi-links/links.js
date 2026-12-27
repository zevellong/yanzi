'use strict'

const { beginSelection, endSelection } = require('./selection')

function webURL (text) {
    if (!text || text.length > 16384 || !/^https?:\/\//i.test(text) || /[\s\\\x00-\x1f\x7f-\x9f]/.test(text)) return
    try {
        const url = new URL(text)
        if (url.hostname && !url.username && !url.password) return url.href
    } catch { /* incomplete URI */ }
}

// xterm 5 keeps OSC 8 destinations on the cells, even if mouse tracking
// prevented its linkifier from seeing a hover before the first press.
function oscTarget (term, cell) {
    const id = cell?.extended?.urlId
    const service = term._core?._oscLinkService ?? term._core?.oscLinkService
    if (id) return service?.getLinkData?.(id)?.uri
}

function underPointer (term, event) {
    const screen = term.element.querySelector('.xterm-screen')
    const buf = term.buffer.active
    if (!screen || buf.type !== 'alternate') return
    const box = screen.getBoundingClientRect()
    const x = Math.floor((event.clientX - box.left) * term.cols / box.width)
    const y = Math.floor((event.clientY - box.top) * term.rows / box.height)
    if (x < 0 || x >= term.cols || y < 0 || y >= term.rows) return
    const row = buf.viewportY + y
    const line = buf.getLine(row)
    const cell = line?.getCell(x)
    // A resolved OSC destination takes precedence over the visible label.
    const destination = oscTarget(term, cell)
    if (destination) return webURL(destination)
    // For bare text, reuse Tabby's detected range and verify it is still here.
    const link = term._core?.linkifier?.currentLink?.link
    if (!line) return
    if (link?.range) {
        const { start, end } = link.range
        if (start.y === row + 1 && end.y === start.y && start.x <= x + 1 && x + 1 <= end.x &&
            line.translateToString(false, start.x - 1, end.x) === link.text) return webURL(link.text)
    }
    // No hover yet. Match only a complete token, not a URL clipped at the edge.
    const text = line.translateToString(true)
    const pos = line.translateToString(false, 0, x).length
    for (const match of text.matchAll(/(?<![^\s(（<])https?:\/\/[^\s<>"'`]+/gi)) {
        if (match.index <= pos && pos < match.index + match[0].length) {
            if (match.index + match[0].length === text.length && line.getCell(term.cols - 1)?.getChars()) return
            // Codex shows Markdown links as Title (https://…). Retain
            // parentheses that belong to a path, e.g. wiki/Foo_(bar).
            let address = match[0]
            const before = text[match.index - 1]
            if (before === '(' && address.endsWith(')') &&
                address.split(')').length > address.split('(').length) address = address.slice(0, -1)
            if (before === '（' && address.endsWith('）')) address = address.slice(0, -1)
            if (pos < match.index + address.length) return webURL(address)
        }
    }
}

function webHints (term, trigger) {
    const buf = term.buffer.active
    if (buf.type !== 'alternate') return []
    const lines = Array.from({ length: term.rows }, (_, i) => buf.getLine(buf.viewportY + i))
    // Match the exact local keystroke, including case. The fixed V2 marker
    // can carry an explicit list of remapped hint keys, e.g. [f,F8].
    if (!lines.some(line => {
        const marker = line?.translateToString(true).match(/yanzi F ·(?: \[([^\]]*)\])?/)
        return marker && (marker[1] ?? 'F').split(',').includes(trigger)
    })) return []
    const hints = []
    for (const line of lines) {
        if (!line) continue
        for (let x = 0; x < term.cols; x++) {
            const cell = line.getCell(x)
            if (!cell?.isBold() || cell.getBgColor() !== 220) continue
            // Track file prefixes too: Backspace can return to a web label.
            const url = webURL(oscTarget(term, cell))
            let key = cell.getChars()
            // The original linked title can begin immediately after the badge.
            while (x + 1 < term.cols) {
                const next = line.getCell(x + 1)
                if (!next?.isBold() || next.getBgColor() !== 220 || webURL(oscTarget(term, next)) !== url) break
                key += next.getChars()
                x++
            }
            if (/^[A-Z]+$/.test(key)) hints.push({ key, url })
        }
    }
    return hints
}

function attachLinks (term, open, enableSelection = false, workspaceOnly = false) {
    const host = term.element
    const cleanup = []
    function listen (name, fn) {
        host.addEventListener(name, fn, true)
        cleanup.push(() => host.removeEventListener(name, fn, true))
    }
    // A manually launched ssh runs in a local profile. Leave unrelated
    // shells alone and only handle visible yanzi workspaces there.
    function allowed () {
        if (!workspaceOnly) return true
        const buf = term.buffer.active
        const footer = buf.getLine(buf.viewportY + term.rows - 1)?.translateToString(true)
        return buf.type === 'alternate' && /^ yanzi (?:PREVIEW|INSERT|1 Output)\b/.test(footer ?? '')
    }
    function consume (event) {
        event.preventDefault()
        event.stopImmediatePropagation()
    }
    let press, trigger, localSelection, lastWeb
    let prefix = ''
    // Capture before both xterm mouse reporting and Tabby's Ctrl+left = right
    // shortcut. Never read or change the clipboard, nor synthesize a click.
    listen('mousedown', event => {
        localSelection = press = trigger = undefined
        if (!event.isTrusted || event.button !== 0 || event.shiftKey || event.altKey || event.metaKey) return
        if (!allowed()) return
        const url = underPointer(term, event)
        // A link must not enter xterm's double-click word selection. For
        // ordinary text keep the opt-in local selection path unchanged.
        if (enableSelection && !event.ctrlKey && !url) {
            press = beginSelection(term, event, url)
            if (press) {
                localSelection = term.buffer.active
                consume(event)
                return
            }
        }
        if (!url) { lastWeb = undefined; return }
        press = { url, x: event.clientX, y: event.clientY }
        consume(event)
    })
    listen('mousemove', event => {
        if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 5) press.moved = true
    })
    listen('mouseup', event => {
        if (!event.isTrusted || event.button !== 0 || !press) return
        const hit = press
        press = undefined
        if (hit.cell) {
            // xterm finishes its native selection on document mouseup.
            endSelection(term, hit, event, underPointer(term, event), open)
            return
        }
        consume(event)
        if (hit.moved || Math.hypot(event.clientX - hit.x, event.clientY - hit.y) > 6) return
        if (!allowed() || underPointer(term, event) !== hit.url) return
        if (event.detail > 1 && lastWeb === hit.url) return
        lastWeb = hit.url
        open(hit.url)
    })
    listen('blur', () => { localSelection = press = trigger = undefined })
    listen('wheel', event => {
        if (event.isTrusted) { prefix = ''; localSelection = press = undefined }
    })
    // A physical trigger and a subsequent physical label are both required.
    // Leave the keys to xterm too so yanzi dismisses its own overlay.
    listen('keydown', event => {
        if (!allowed()) { trigger = undefined; return }
        if (!event.isTrusted || event.key === 'Shift') return
        if (event.key === 'Escape' && localSelection && localSelection === term.buffer.active &&
            term.hasSelection() && !event.ctrlKey && !event.altKey && !event.metaKey) {
            term.clearSelection()
            localSelection = press = trigger = undefined
            consume(event)
            return
        }
        localSelection = press = undefined
        if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || term.buffer.active.type !== 'alternate') {
            trigger = undefined
            return
        }
        // xterm normally collapses Shift+Space into Space. Only encode a
        // physical key for the focused, explicitly advertised Side pager.
        if (event.shiftKey && event.key === ' ' && typeof term.input === 'function') {
            const buf = term.buffer.active
            const footer = buf.getLine(buf.viewportY + term.rows - 1)?.translateToString(true) ?? ''
            if (/(?:^|│) PREVIEW · SIDE  Space\/Shift\+Space\b/.test(footer)) {
                consume(event)
                trigger = undefined
                term.input('\x1b[32;2u', true)
                return
            }
        }
        if (event.key === 'Backspace') {
            prefix = prefix.slice(0, -1)
            return
        }
        if (event.repeat) return
        if (trigger && /^[a-z]$/i.test(event.key)) {
            const next = prefix + event.key.toUpperCase()
            const matches = webHints(term, trigger).filter(h => h.key.startsWith(next))
            if (matches.some(h => h.key === next)) {
                trigger = undefined
                if (matches.length === 1 && matches[0].url) open(matches[0].url)
                return
            }
            if (matches.length) {
                prefix = next
                return
            }
        }
        prefix = ''
        trigger = /^[!-~]$|^F(?:[1-9]|1[0-2])$/.test(event.key) ? event.key : undefined
    })
    return () => cleanup.forEach(remove => remove())
}

module.exports = { attachLinks, webURL }
