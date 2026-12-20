const sharp = require(process.cwd() + '/users/node_modules/sharp');
const src = 'users/public/icon.svg';
const jobs = [
  ['users/public/favicon-32x32.png', 32],
  ['users/public/favicon-16x16.png', 16],
  ['users/public/apple-touch-icon.png', 180],
  ['users/public/favicon-48x48.png', 48],
  ['users/public/icon-192.png', 192],
  ['users/public/icon-512.png', 512],
];
(async () => {
  for (const [out, size] of jobs) {
    await sharp(src, { density: 384 }).resize(size, size).png({ compressionLevel: 9 }).toFile(out);
    console.log('wrote', out);
  }
})().catch((e) => { console.error(e); process.exit(1); });
