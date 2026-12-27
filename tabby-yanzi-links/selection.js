'use strict'

// Keep ordinary drags in Tabby's selection engine, as with Shift + drag.
// Opt in only on a recognizable yanzi Output screen with xterm SGR mouse
// tracking. In particular, never capture Visual, Find or a split's Side.
function outputCell (term, event) {
    const core = term._core
    const mouse = core?.coreMouseService
    const buf = term.buffer.active
    if (buf.type !== 'alternate' || mouse?.activeEncoding !== 'SGR' ||
        !['DRAG', 'ANY', 'VT200'].includes(mouse.activeProtocol) ||
        !mouse.triggerMouseEvent || !core._selectionService?.handleMouseDown ||
        !core._mouseService?.getMouseReportCoords || !core.screenElement) return
    const pos = core._mouseService.getMouseReportCoords(event, core.screenElement)
    if (!pos) return
    const line = row => buf.getLine(buf.viewportY + row)?.translateToString(true) ?? ''
    const status = line(term.rows - 1)
    if (!/^ yanzi PREVIEW · OUTPUT\s/.test(status)) return
    // The Chinese status text occupies more cells than JS characters.
    if (status.includes('│')) {
        const bar = buf.getLine(buf.viewportY + term.rows - 1)
        if (bar.translateToString(false, 0, pos.col + 1).includes('│')) return
    }
    const footer = line(term.rows - 2).split('│')[0]
    if (!/^  (arrows\/hjkl|arrows move|v mark|m mark|enter open link)/.test(footer) ||
        /o swap|esc clear|y\/\^c copy/.test(footer)) return
    // Leave the composer to the host. It may contain a wrapped draft.
    let end = term.rows - 5
    for (let i = end; i >= Math.max(0, end - 20); i--) {
        const text = line(i).split('│')[0]
        if (/^›/.test(text)) {
            end = i - 1
            break
        }
        if (!text.trim() || text.startsWith('────────')) break
    }
    if (pos.row < 0 || pos.row >= end) return
    return { ...pos, text: line(pos.row), status }
}

function beginSelection (term, event, url) {
    const cell = outputCell(term, event)
    if (!cell) return
    const local = new MouseEvent('mousedown', {
        button: 0, buttons: 1, shiftKey: true, detail: event.detail,
        clientX: event.clientX, clientY: event.clientY,
    })
    const service = term._core._selectionService
    if (!service.shouldForceSelection?.(local)) return
    term.focus()
    service.handleMouseDown(local)
    return { cell, url, x: event.clientX, y: event.clientY }
}

function endSelection (term, hit, event, url, open) {
    if (event.detail > 1 || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey ||
        hit.moved || term.hasSelection() || Math.hypot(event.clientX - hit.x, event.clientY - hit.y) > 5) return
    const current = outputCell(term, event)
    if (!current || current.col !== hit.cell.col || current.row !== hit.cell.row ||
        current.status !== hit.cell.status || current.text !== hit.cell.text || url !== hit.url) return
    if (url) {
        open(url)
        return
    }
    // The same physical click ended on the same cell. Let xterm encode it,
    // without dispatching DOM events or submitting text from the screen.
    const mouse = term._core.coreMouseService
    const { col, row, x, y } = current
    const click = { col, row, x, y, button: 0, ctrl: false, alt: false, shift: false }
    mouse.triggerMouseEvent({ ...click, action: 1 }) // down
    mouse.triggerMouseEvent({ ...click, action: 0 }) // up
}

module.exports = { beginSelection, endSelection }
