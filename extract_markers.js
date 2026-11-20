/**
 * Extrator dos marcadores canonicos do mapa de Ancaria.
 */

const https = require('https');
const fs = require('fs');
const path = require('path');

const url = 'https://sacredmap.netlify.app/assets/index-9seA4cpA.js';

https.get(url, (res) => {
  let body = '';
  res.on('data', (d) => (body += d));
  res.on('end', () => {
    const idx = body.indexOf('var Mo={');
    if (idx === -1) {
      console.error('Objeto Mo nao encontrado.');
      process.exit(1);
    }
    const end = body.indexOf('};', idx) + 1;
    const moStr = body.substring(idx + 'var Mo='.length, end);
    const obj = eval('(' + moStr + ')');

    // Metadados confirmados fora do catalogo visual publicado.
    const portalBits = [12, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 19, 20];
    obj.portals?.markers?.forEach((marker, index) => {
      marker.portalBit = portalBits[index];
    });

    // A issue #3 do projeto de origem documenta as coordenadas de tile
    // (3565, 3743) obtidas do script do jogo para D'Cay. A projecao exata
    // resulta em (24888, 14616), substituindo o alinhamento visual antigo.
    const dcay = obj.dragons?.markers?.find((marker) => marker.id === 'dragon-2');
    if (dcay) {
      Object.assign(dcay, {
        x: 24888,
        y: 14616,
        gameX: 3565,
        gameY: 3743,
        coordinateSource: 'Sacred game script, documented in sacred-interactive-map issue #3'
      });
    }

    const outDir = path.join(__dirname, 'data');
    if (!fs.existsSync(outDir)) {
      fs.mkdirSync(outDir, { recursive: true });
    }

    const outFile = path.join(outDir, 'markers.json');
    fs.writeFileSync(outFile, JSON.stringify(obj, null, 2), 'utf-8');

    let total = 0;
    for (const k of Object.keys(obj)) {
      const count = obj[k]?.markers?.length || 0;
      total += count;
      console.log(`${k}: ${count} marcadores`);
    }
    console.log(`Total: ${total} marcadores gravados em ${outFile}`);
  });
}).on('error', (err) => {
  console.error('Erro na requisicao:', err.message);
  process.exit(1);
});

