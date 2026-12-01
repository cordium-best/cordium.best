const fs = require('node:fs');
const crypto = require('node:crypto');
const { transform } = require('lightningcss');
const { minify } = require('terser');
(async () => {
  const css = transform({ filename: 'site.css', code: fs.readFileSync('static/site.css'), minify: true }).code;
  const js = (await minify(fs.readFileSync('static/site.js', 'utf8'))).code;
  fs.writeFileSync('static/site.min.css', css);
  fs.writeFileSync('static/site.min.js', js);
  const hash = value => crypto.createHash('sha256').update(value).digest('hex').slice(0, 12);
  let app = fs.readFileSync('app.py', 'utf8');
  app = app.replace(/\/static\/site\.min\.css\?v=[a-z0-9]+/g, '/static/site.min.css?v=' + hash(css));
  app = app.replace(/\/static\/site\.min\.js\?v=[a-z0-9]+/g, '/static/site.min.js?v=' + hash(js));
  if (fs.existsSync('static/connectors.js')) app = app.replace(/\/static\/connectors\.js\?v=[a-z0-9]+/g, '/static/connectors.js?v=' + hash(fs.readFileSync('static/connectors.js')));
  fs.writeFileSync('app.py', app);
  if (fs.existsSync('templates/admin/base.html')) {
    let base = fs.readFileSync('templates/admin/base.html', 'utf8');
    for (const name of ['admin.css', 'admin.js']) {
      base = base.replace(new RegExp('/static/' + name.replace('.', '\\.') + '\\?v=[a-z0-9]+', 'g'), '/static/' + name + '?v=' + hash(fs.readFileSync('static/' + name)));
    }
    fs.writeFileSync('templates/admin/base.html', base);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
