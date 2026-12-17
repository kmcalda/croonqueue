import type { WsMessage } from './types';

export type SocketStatus = 'connecting' | 'open' | 'closed';

export interface SocketHandlers {
	onMessage: (message: WsMessage) => void;
	onStatus?: (status: SocketStatus) => void;
	onFatal?: (code: number, reason: string) => void;
}

const FATAL_CODES = new Set([4400, 4401, 4404, 4409]);

export class RoomSocket {
	private ws: WebSocket | null = null;
	private stopped = false;
	private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
	private pingTimer: ReturnType<typeof setInterval> | null = null;
	private retry = 0;
	private readonly url: string;
	private readonly handlers: SocketHandlers;

	constructor(url: string, handlers: SocketHandlers) {
		this.url = url;
		this.handlers = handlers;
	}

	connect(): void {
		if (this.stopped) return;
		this.handlers.onStatus?.('connecting');
		let socket: WebSocket;
		try {
			socket = new WebSocket(this.url);
		} catch {
			this.scheduleReconnect();
			return;
		}
		this.ws = socket;
		socket.onopen = () => {
			if (this.stopped) {
				socket.close();
				return;
			}
			this.retry = 0;
			this.handlers.onStatus?.('open');
			this.startPing();
		};
		socket.onmessage = (event) => {
			let payload: unknown;
			try {
				payload = JSON.parse(String(event.data));
			} catch {
				return;
			}
			if (payload && typeof payload === 'object') {
				const message = payload as WsMessage;
				if (message.type === 'room_closed') {
					if (this.stopped) return;
					this.stopped = true;
					this.stopPing();
					if (this.reconnectTimer !== null) {
						clearTimeout(this.reconnectTimer);
						this.reconnectTimer = null;
					}
					const active = this.ws;
					this.ws = null;
					const reason =
						typeof message.reason === 'string' && message.reason
							? message.reason
							: 'Room ended';
					this.handlers.onStatus?.('closed');
					this.handlers.onFatal?.(4404, reason);
					try {
						active?.close();
					} catch {
						// ignore
					}
					return;
				}
				this.handlers.onMessage(message);
			}
		};
		socket.onclose = (event) => {
			this.stopPing();
			if (this.ws === socket) this.ws = null;
			if (this.stopped) {
				this.handlers.onStatus?.('closed');
				return;
			}
			if (FATAL_CODES.has(event.code)) {
				this.stopped = true;
				this.handlers.onStatus?.('closed');
				this.handlers.onFatal?.(event.code, event.reason || '');
				return;
			}
			this.scheduleReconnect();
		};
		socket.onerror = () => {
			// onclose handles reconnect/fatal reporting.
		};
	}

	private startPing(): void {
		this.stopPing();
		this.pingTimer = setInterval(() => {
			if (this.ws && this.ws.readyState === WebSocket.OPEN) {
				this.ws.send(JSON.stringify({ type: 'ping' }));
			}
		}, 20000);
	}

	private stopPing(): void {
		if (this.pingTimer !== null) {
			clearInterval(this.pingTimer);
			this.pingTimer = null;
		}
	}

	private scheduleReconnect(): void {
		if (this.stopped || this.reconnectTimer !== null) return;
		this.handlers.onStatus?.('connecting');
		const delay = Math.min(5000, 500 * 2 ** Math.min(this.retry, 4));
		this.retry += 1;
		this.reconnectTimer = setTimeout(() => {
			this.reconnectTimer = null;
			this.connect();
		}, delay);
	}

	send(message: Record<string, unknown>): boolean {
		if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
		try {
			this.ws.send(JSON.stringify(message));
			return true;
		} catch {
			return false;
		}
	}

	close(): void {
		this.stopped = true;
		this.stopPing();
		if (this.reconnectTimer !== null) {
			clearTimeout(this.reconnectTimer);
			this.reconnectTimer = null;
		}
		if (this.ws) {
			const socket = this.ws;
			this.ws = null;
			socket.close();
		}
		this.handlers.onStatus?.('closed');
	}
}
