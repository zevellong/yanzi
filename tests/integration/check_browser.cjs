// Offline Codex fixture in a real browser. Requires Chromium and playwright-core.
const { chromium } = require('playwright-core');
const { spawn, execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { once } = require('node:events');
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(probe, label) {
  for (let i = 0; i < 120; ++i) {
    const value = await probe();
    if (value) return value;
    await wait(80);
  }
  throw Error('Timeout: ' + label);
}
async function run() {
  const root = fs.mkdtempSync('/tmp/yanzi-browser-');
  const fixture = 'import runpy,sys,json,pathlib; print(json.dumps(runpy.run_path("check.py")["fixture"](pathlib.Path(sys.argv[1]))))';
  const [env, sid] = JSON.parse(execFileSync('/usr/bin/python3', ['-IBc',fixture,root], {cwd:__dirname}));
  const ttyd = execFileSync('which', ['ttyd'], {encoding:'utf8'}).trim();
  fs.symlinkSync(ttyd, path.join(root,'ttyd'));
  const encoder = execFileSync('which', ['chafa'], {encoding:'utf8'}).trim();
  const wrapper = path.join(root,'chafa');
  fs.writeFileSync(wrapper, '#!/bin/sh\nexec env HOME="$ENC_HOME" "$ENC_BIN" "$@"\n', {mode:0o700});
  Object.assign(env,{ENC_HOME:process.env.HOME,ENC_BIN:encoder});
  Object.assign(env,{TMPDIR:root,TMUX_TMPDIR:root,PATH:root+':'+env.PATH,SSH_TTY:'/dev/pts/1',SSH_CONNECTION:'192.0.2.1 41234 203.0.113.9 2222', DISPLAY:':987'});
  const launch = spawn(path.join(__dirname,'../../yanzi_cli/workspace/yanzi'),['--web','--port','0','--no-daemon','resume',sid], {cwd:root,env});
  const exit = once(launch, 'exit');
  let log = '', browser, socket, page;
  launch.stdout.on('data', d => log += d);
  launch.stderr.on('data', d => process.stderr.write(d));
  const tm = (...args) => execFileSync('tmux',['-S',socket,...args], {encoding:'utf8'}).trim();
  const focus = () => tm('display','-p','#{pane_id}:#{@preview}');
  const screen = async () => page.evaluate(() => {
    const t = window.term;
    if(!t?.buffer) return [];
    const b = t.buffer.active;
    return Array.from({length:t.rows},(_,i)=>b.getLine(b.viewportY+i)?.translateToString(true) || '');
  });
  const click = async (match, offset = 2) => {
    const p = await until(async () => {
      const lines = await screen();
      const row = lines.findIndex(l => l.includes(match));
      if(row < 0) return;
      const col = lines[row].indexOf(match)+offset;
      return page.evaluate(({row,col})=>{
        const r=document.querySelector('.xterm-screen').getBoundingClientRect();
        return [r.left+(col+.5)*r.width/term.cols,r.top+(row+.5)*r.height/term.rows];
      },{row,col});
    }, match);
    await page.mouse.click(...p);
  };
  try {
    const port = (await until(()=>log.match(/127\.0\.0\.1:(\d+)\//),'ready'))[1];
    assert.ok(log.includes("ssh -N -p 2222 -L 127.0.0.1:"+port+":127.0.0.1:"+port));
    assert.ok(log.includes("@203.0.113.9"));
    assert.ok(log.includes("2. 在本机浏览器打开") && log.includes("3. 使用本次网页登录信息"));
    const password = log.match(/密码\s+(\S+)/)[1];
    const origin = 'http://127.0.0.1:'+port;
    assert.equal((await fetch(origin)).status,401);
    browser = await chromium.launch({executablePath:'/usr/bin/chromium',headless:true});
    page = await browser.newPage({viewport:{width:1560,height:900},httpCredentials:{username:'yanzi',password}});
    page.on('console', msg => {if(msg.text().includes('Sixel'))console.log(msg.text());});
    await page.goto(origin);
    await until(async()=> (await screen()).some(l=>l.includes('ReportLabel')), 'Codex');
    socket = path.join(root,fs.readdirSync(root).find(f=>f.startsWith("yanzi-")),'mux');
    console.log('Browser terminal',tm('display','-p','#{client_termfeatures} #{client_cell_width}x#{client_cell_height}'));
    await page.keyboard.type('draft-check');
    await until(async()=> (await screen()).some(l=>l.includes('draft-check')),'draft');
    await click('ReportLabel');
    await until(async()=> (await screen()).some(l=>l.includes('PROBE_OK')),'preview');
    assert.equal(focus(),'%0:');
    await click('PROBE_OK');
    await until(()=>focus()==='%1:1','Side focus');
    await click('Link test');
    await until(()=>focus()==='%0:1','Output focus');
    await click('draft-check');
    await until(()=>focus()==='%0:','Insert focus');
    await click('Link test');
    await until(()=>focus()==='%0:1','Output from Insert');
    await click('draft-check');
    await until(()=>focus()==='%0:','Insert from Output');
    await page.mouse.move(1300,250);
    await page.mouse.wheel(0,120);
    await wait(300);
    assert.equal(focus(),'%0:');
    assert.ok((await screen()).some(l=>l.includes('draft-check')));
    console.log('PASS Chromium click to preview, focus all three regions, draft and wheel');
    await click('PNGLabel');
    await until(()=>tm('capturep','-p','-t','%1').includes('plot.png'),'PNG');
    await until(()=>tm('capturep','-p','-t','%1').includes('PNG · Sixel'),'Sixel image');
    console.log('PASS PNG Sixel');
    await browser.close();
    browser = null;
    await until(()=>launch.exitCode!==null,'server exit');
    await until(()=>!fs.existsSync(path.dirname(socket)),'cleanup');
    console.log('PASS tab disconnect cleans the port and workspace');
  } catch (e) {
    if(page && browser) console.error((await screen()).filter(l=>l.trim()).join('\n').slice(-1250));
    throw e;
  } finally {
    if(browser) await browser.close();
    if(launch.exitCode===null) launch.kill('SIGTERM');
    await exit;
    fs.rmSync(root,{recursive:true,force:true});
  }
}
run().catch(err=>{console.error(err);process.exitCode=1;});
