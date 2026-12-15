function get(key: string): string | null {
	if (typeof localStorage === 'undefined') return null;
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

function set(key: string, value: string): void {
	if (typeof localStorage === 'undefined') return;
	try {
		localStorage.setItem(key, value);
	} catch {
		// Storage may be unavailable in private mode; the UI still works for the session.
	}
}

function remove(key: string): void {
	if (typeof localStorage === 'undefined') return;
	try {
		localStorage.removeItem(key);
	} catch {
		// ignore
	}
}

export function getTvToken(code: string): string | null {
	return get(`croonqueue.tv.${code.toUpperCase()}`);
}

export function setTvToken(code: string, token: string): void {
	set(`croonqueue.tv.${code.toUpperCase()}`, token);
}

export function getGuestToken(code: string): string | null {
	return get(`croonqueue.guest.${code.toUpperCase()}`);
}

export function setGuestToken(code: string, token: string): void {
	set(`croonqueue.guest.${code.toUpperCase()}`, token);
}

export function clearGuestToken(code: string): void {
	remove(`croonqueue.guest.${code.toUpperCase()}`);
}

export function getHostPin(code: string): string | null {
	return get(`croonqueue.host.${code.toUpperCase()}`);
}

export function setHostPin(code: string, pin: string): void {
	set(`croonqueue.host.${code.toUpperCase()}`, pin);
}

export function clearHostPin(code: string): void {
	remove(`croonqueue.host.${code.toUpperCase()}`);
}
