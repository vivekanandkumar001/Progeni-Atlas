const sharp = require(process.cwd() + '/admin/node_modules/sharp');
const src = 'admin/public/icon.svg';
const jobs = [
  ['admin/public/favicon-32x32.png', 32],
  ['admin/public/favicon-16x16.png', 16],
  ['admin/public/apple-touch-icon.png', 180],
  ['admin/public/favicon-48x48.png', 48],
  ['admin/public/icon-192.png', 192],
  ['admin/public/icon-512.png', 512],
];
(async () => {
  for (const [out, size] of jobs) {
    await sharp(src, { density: 384 }).resize(size, size).png({ compressionLevel: 9 }).toFile(out);
    console.log('wrote', out);
  }
})().catch((e) => { console.error(e); process.exit(1); });
