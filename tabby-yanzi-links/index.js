'use strict'

const { Injectable, NgModule } = require('@angular/core')
const { TerminalDecorator } = require('tabby-terminal')
const { attachLinks } = require('./links')
const { localSelection } = require('./package.json')

class ClientLinks extends TerminalDecorator {
    constructor () {
        super()
        this.detachLinks = new WeakMap()
    }

    attach (tab) {
        const term = tab.frontend?.xterm
        if (!term?.element || this.detachLinks.has(tab)) return
        this.detachLinks.set(tab, attachLinks(term, url => tab.platform.openExternal(url), localSelection, tab.profile?.type !== 'ssh'))
    }

    detach (tab) {
        this.detachLinks.get(tab)?.()
        this.detachLinks.delete(tab)
        super.detach(tab)
    }
}

Injectable()(ClientLinks)
class ClientLinksModule {}
NgModule({ providers: [{ provide: TerminalDecorator, useClass: ClientLinks, multi: true }] })(ClientLinksModule)
exports.default = ClientLinksModule
