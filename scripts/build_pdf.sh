#!/usr/bin/env bash
# report.md -> report.pdf (pandoc to HTML, Chromium prints it). Run from the repo root.
set -e
pandoc report.md -s --embed-resources -c scripts/report.css -o /tmp/report.html --metadata pagetitle="PA4 report"
node -e "
const { chromium } = require('playwright');
(async () => { const b = await chromium.launch(); const p = await b.newPage();
  await p.goto('file:///tmp/report.html'); await p.pdf({ path: 'report.pdf', format: 'A4',
  margin: { top: '14mm', bottom: '14mm', left: '15mm', right: '15mm' } }); await b.close(); })();"
echo "wrote report.pdf"
