import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const webDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const buildDir = path.join(webDir, 'build');
const immutableDir = path.join(buildDir, '_app', 'immutable');
const templatePath = path.join(webDir, 'static', 'service-worker.js');
const outputPath = path.join(buildDir, 'service-worker.js');

function walk(dir) {
	const entries = [];
	for (const entry of readdirSync(dir, { withFileTypes: true })) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) entries.push(...walk(full));
		else if (entry.isFile()) entries.push(full);
	}
	return entries;
}

if (!existsSync(buildDir) || !existsSync(immutableDir)) {
	console.error('Service worker build failed: web/build/_app/immutable is missing. Run vite build first.');
	process.exit(1);
}

const assetUrls = walk(immutableDir)
	.map((file) => '/_app/immutable/' + path.relative(immutableDir, file).split(path.sep).join('/'))
	.sort();
const buildId = createHash('sha256').update(assetUrls.join('\n')).digest('hex').slice(0, 10);

let template = readFileSync(templatePath, 'utf8');
const precacheMarker = '/* @__BUILD_PRECACHE__ */ []';
const cacheIdMarker = "'shell-__BUILD_ID__'";
if (!template.includes(precacheMarker) || !template.includes(cacheIdMarker)) {
	console.error('Service worker build failed: template markers are missing.');
	process.exit(1);
}

template = template
	.replace(precacheMarker, () => JSON.stringify(assetUrls, null, '\t'))
	.replace(cacheIdMarker, () => `'shell-${buildId}'`);

writeFileSync(outputPath, template);
console.log(`Generated service worker: ${assetUrls.length} immutable assets, cache shell-${buildId}`);
