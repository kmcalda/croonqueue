let apiPromise: Promise<any> | null = null;

export function loadYouTubeApi(): Promise<any> {
	if (typeof window === 'undefined') {
		return Promise.reject(new Error('YouTube API is browser-only'));
	}
	const existing = (window as any).YT;
	if (existing && existing.Player) {
		return Promise.resolve(existing);
	}
	if (apiPromise) return apiPromise;
	apiPromise = new Promise((resolve, reject) => {
		const previous = (window as any).onYouTubeIframeAPIReady;
		(window as any).onYouTubeIframeAPIReady = () => {
			if (typeof previous === 'function') previous();
			const yt = (window as any).YT;
			if (yt && yt.Player) resolve(yt);
			else reject(new Error('YouTube IFrame API did not initialize'));
		};
		const script = document.createElement('script');
		script.src = 'https://www.youtube.com/iframe_api';
		script.async = true;
		script.onerror = () => reject(new Error('Could not load the YouTube player'));
		document.head.appendChild(script);
		setTimeout(() => {
			const yt = (window as any).YT;
			if (yt && yt.Player) resolve(yt);
		}, 8000);
	});
	return apiPromise;
}

export function youtubeErrorMessage(code: number): string {
	switch (code) {
		case 2:
			return 'Invalid video request';
		case 5:
			return 'YouTube player could not play this video';
		case 100:
			return 'Video not found';
		case 101:
		case 150:
			return 'This video does not allow embedding';
		default:
			return 'Playback failed';
	}
}
