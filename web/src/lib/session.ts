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

const TV_PREFIX = 'croonqueue.tv.';
const GUEST_PREFIX = 'croonqueue.guest.';
const HOST_PREFIX = 'croonqueue.host.';
const TV_LAST_KEY = 'croonqueue.tv.last';
const GUEST_LAST_KEY = 'croonqueue.guest.last';
const HOST_LAST_KEY = 'croonqueue.host.last';
const ROOM_CODE_RE = /^[A-Z0-9]{6}$/;

function listSessions(
	prefix: string,
	lastKey: string,
	getToken: (code: string) => string | null
): Array<{ code: string; token: string }> {
	const sessions: Array<{ code: string; token: string }> = [];
	const seen = new Set<string>();
	const add = (rawCode: string, token: string | null) => {
		const code = rawCode.toUpperCase();
		if (!ROOM_CODE_RE.test(code) || !token || seen.has(code)) return;
		seen.add(code);
		sessions.push({ code, token });
	};
	const last = get(lastKey);
	if (last) add(last, getToken(last));
	if (typeof localStorage !== 'undefined') {
		try {
			for (let index = 0; index < localStorage.length; index += 1) {
				const key = localStorage.key(index);
				if (!key || !key.startsWith(prefix)) continue;
				const code = key.slice(prefix.length);
				add(code, localStorage.getItem(key));
			}
		} catch {
			// ignore storage failures
		}
	}
	return sessions;
}

export function getTvToken(code: string): string | null {
	return get(`${TV_PREFIX}${code.toUpperCase()}`);
}

export function setTvToken(code: string, token: string): void {
	const normalized = code.toUpperCase();
	set(`${TV_PREFIX}${normalized}`, token);
	set(TV_LAST_KEY, normalized);
}

export function clearTvToken(code: string): void {
	const normalized = code.toUpperCase();
	remove(`${TV_PREFIX}${normalized}`);
	if (get(TV_LAST_KEY) === normalized) remove(TV_LAST_KEY);
}

export function listTvSessions(): Array<{ code: string; token: string }> {
	return listSessions(TV_PREFIX, TV_LAST_KEY, getTvToken);
}

export function getGuestToken(code: string): string | null {
	return get(`${GUEST_PREFIX}${code.toUpperCase()}`);
}

export function setGuestToken(code: string, token: string): void {
	const normalized = code.toUpperCase();
	set(`${GUEST_PREFIX}${normalized}`, token);
	set(GUEST_LAST_KEY, normalized);
}

export function clearGuestToken(code: string): void {
	const normalized = code.toUpperCase();
	remove(`${GUEST_PREFIX}${normalized}`);
	if (get(GUEST_LAST_KEY) === normalized) remove(GUEST_LAST_KEY);
}

export function listGuestSessions(): Array<{ code: string; token: string }> {
	return listSessions(GUEST_PREFIX, GUEST_LAST_KEY, getGuestToken);
}

export function getHostPin(code: string): string | null {
	return get(`${HOST_PREFIX}${code.toUpperCase()}`);
}

export function setHostPin(code: string, pin: string): void {
	const normalized = code.toUpperCase();
	set(`${HOST_PREFIX}${normalized}`, pin);
	set(HOST_LAST_KEY, normalized);
}

export function clearHostPin(code: string): void {
	const normalized = code.toUpperCase();
	remove(`${HOST_PREFIX}${normalized}`);
	if (get(HOST_LAST_KEY) === normalized) remove(HOST_LAST_KEY);
}

export function listHostSessions(): Array<{ code: string; pin: string }> {
	return listSessions(HOST_PREFIX, HOST_LAST_KEY, getHostPin).map(({ code, token }) => ({
		code,
		pin: token
	}));
}

export function clearRoomSessions(code: string): void {
	clearTvToken(code);
	clearGuestToken(code);
	clearHostPin(code);
}
