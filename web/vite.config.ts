import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

export default defineConfig({
	plugins: [
		sveltekit({
			adapter: adapter({
				pages: 'build',
				assets: 'build',
				fallback: '200.html',
				precompress: false,
				strict: true
			})
		})
	],
	build: {
		// LG webOS TV browsers ship older Chromium engines (webOS 5/6/22+).
		// Downlevel app syntax so the bundle parses on Chromium 61+ while
		// legacy-polyfills.js backfills missing runtime APIs.
		target: 'chrome61'
	},
	server: {
		proxy: {
			'/api': {
				target: 'http://127.0.0.1:8000',
				changeOrigin: false
			},
			'/ws': {
				target: 'ws://127.0.0.1:8000',
				ws: true,
				changeOrigin: false
			},
			'/health': {
				target: 'http://127.0.0.1:8000',
				changeOrigin: false
			}
		}
	}
});
