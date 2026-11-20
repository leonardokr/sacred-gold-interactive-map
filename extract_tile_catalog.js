const https = require('https');
const fs = require('fs');
const path = require('path');

https.get('https://sacredmap.netlify.app/assets/index-9seA4cpA.js', (res) => {
  let body = '';
  res.on('data', (d) => (body += d));
  res.on('end', () => {
    const re = /\.\.\/\.\.\/assets\/tiles\/(\d+)\/([0-9_]+)\.webp["']:.*?import\([`'"]\.\/([^`'"]+)[`'"]\)/g;
    let m;
    const tileMap = {};
    while ((m = re.exec(body)) !== null) {
      const key = `${m[1]}/${m[2]}`;
      tileMap[key] = m[3];
    }
    const count = Object.keys(tileMap).length;
    console.log(`Total tiles catalogados: ${count}`);

    const outFile = path.join(__dirname, 'data', 'tile_catalog.json');
    fs.writeFileSync(outFile, JSON.stringify(tileMap, null, 2), 'utf-8');
    console.log(`Catalogo de tiles salvo em ${outFile}`);
  });
});

