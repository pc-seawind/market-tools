// Standalone development check, no server or market access. Feed via growth_v416_xlsx.py.
'use strict'
const {readFileSync} = require('node:fs')
const HF = require(process.argv[2])
const {src, cached, reference, tickers} = JSON.parse(readFileSync(0, 'utf8'))
const book = HF.buildFromSheets(src, {
  licenseKey: 'gpl-v3', precisionRounding: 14, smartRounding: false,
})
const cell = (name, r, c) => ({sheet: book.getSheetId(name), row: r - 1, col: c - 1})
const get = (...addr) => book.getCellValue(cell(...addr))
const put = (name, r, c, v) => book.setCellContents(cell(name,r,c), [[v]])
function close(actual, expected, key) {
  if (expected === null && actual === '') return
  if (!Number.isFinite(actual) || !Number.isFinite(expected) ||
      Math.abs(actual - expected) > 5e-9 * Math.max(1, Math.abs(expected)))
    throw Error(JSON.stringify({key,actual,expected}))
}
function verifyDefault() {
  let n = 0
  for (const [s, sheet] of Object.entries(src))
    sheet.forEach((row, r) => row.forEach((x, c) => {
      if (typeof x !== 'string' || !x.startsWith('=')) return
      close(get(s,r+1,c+1), cached[s][r][c], [s,r+1,c+1])
      n++
    }))
  return n
}
const formulas = verifyDefault()
const main = '八股总览', controls = '经营假设', fast = '高速延续', cash = '现金临界'
const mem = '存储回落', excess = '超额回报'
function years(r) {
  for (let j=0; j<=10; j++) if (get(fast,r+j,13)===1) return j
  return null
}
let values = 0, roots = 0, losses = 0
for (let i=5;i<=12;i++) {
  const id = tickers[i-5]
  const set = (c,v) => put(controls,i,c,v)
  const check = key => { close(get(main,i,10), reference[id+'-'+key], [id,key]); values++ }
  const g = get(controls,i,4), m = get(controls,i,5)
  const a = get(controls,i,7), h = get(controls,i,8)
  check('link-0.1')
  set(9,30); check('cash30-0.1')
  set(9,0); set(10,1); check('capital_annual-0.1')
  if (i===7) close(years(17),9,'optics full-year')
  if (i===10) close(years(5),4,'compute full-year')
  set(10,0)
  for (const w of [0.08,0.1,0.12]) {
    set(3,w); check('link-'+w)
    if (i===7) close(years(17),({'0.08':5,'0.1':6,'0.12':8})[w],'optics rate')
    if (i===10) close(years(5),w===0.08?3:4,'compute rate')
  }
  set(3,0.1); set(5,h); set(7,1); check('normal28-0.1')
  set(4,0); set(5,get('资本系数',i,3)); check('flat-0.1')
  set(5,-0.30)
  if (get(main,i,10)!=='') throw Error('non-positive steady state')
  losses++
  set(5,m); set(4,g); set(7,a); check('link-0.1')
  // Both the growth-rate and the operating-margin solutions should recover zero cash.
  for (const [delay,base] of [[0,0],[30,0],[0,1]]) {
    set(9,delay); set(10,base)
    for (const [c,z,start] of [[4,7,g],[5,10,m]]) {
      const root = get(cash,i,z)
      if (root==='') continue
      if (!Number.isFinite(root)) throw Error([id,c,z,root])
      set(c,root)
      close(get(main,i,8),0,[id,'cash',c,root,delay,base])
      set(c,start); roots++
    }
  }
  set(10,0); set(9,0)
}
for (const [row,minimum] of [[8,12],[21,27]]) {
  close(get(excess,row,8),minimum,'required duration')
  const difference = n => { put(excess,row,9,n); return get(excess,row,12) }
  if (!(difference(minimum-1)<0 && difference(minimum)>=0)) throw Error('excess duration')
  put(excess,row,9,0); close(get(excess,row,10),get(excess,row,6),'zero years')
  put(excess,row,9,minimum)
}
for(let r=5;r<=8;r++) {
  const n=get(mem,r,12), price=get(mem,r,11)
  if (!(get(mem,r,13)>=price)) throw Error('insufficient')
  put(mem,r,12,n-1)
  if (!(get(mem,r,13)<price)) throw Error('not minimal')
  put(mem,r,12,0); close(get(mem,r,13),get(mem,r,10),'immediate')
  put(mem,r,12,n)
}
verifyDefault()
process.stdout.write(JSON.stringify({
  engine: 'HyperFormula '+HF.version, sheets:Object.keys(src).length,
  formulas, errors:0, valuationChecks:values, cashRootChecks:roots,
  terminalLossChecks:losses, memoryBoundaries:4, cohortBoundaries:2,
  restored:true,
}, null, 2)+'\n')
