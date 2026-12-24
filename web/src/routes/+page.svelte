<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import {
		ApiError,
		closeRoom,
		closeRoomWithHostPin,
		createRoom,
		getHostState,
		getRoom,
		getTvState,
		leaveRoom
	} from '#lib/api';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import Icon from '#lib/components/Icon.svelte';
	import { formatRoomCodeInput } from '#lib/format';
	import {
		clearGuestToken,
		clearHostPin,
		clearRoomSessions,
		clearTvToken,
		listGuestSessions,
		listHostSessions,
		listTvSessions,
		setGuestToken,
		setHostPin,
		setTvToken
	} from '#lib/session';
	import type { RoomSnapshot } from '#lib/types';

	interface TvSession {
		code: string;
		token: string;
		room: RoomSnapshot;
	}
	interface GuestSession {
		code: string;
		token: string;
		room: RoomSnapshot;
	}
	interface HostSession {
		code: string;
		pin: string;
		room: RoomSnapshot;
	}
	interface PendingConfirm {
		title: string;
		message: string;
		confirmLabel: string;
		cancelLabel: string;
		action: () => void | Promise<void>;
	}
	interface BeforeInstallPromptEvent extends Event {
		prompt: () => Promise<void>;
		userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform?: string }>;
	}

	let code = $state('');
	let actionMode = $state<'join' | 'host'>('join');
	let creating = $state(false);
	let error = $state('');
	let notice = $state('');
	let activeTv = $state<TvSession | null>(null);
	let activeGuest = $state<GuestSession | null>(null);
	let activeHost = $state<HostSession | null>(null);
	let checkingSession = $state(false);
	let sessionBusy = $state(false);
	let confirmOpen = $state(false);
	let pendingConfirm = $state<PendingConfirm | null>(null);
	let installPrompt = $state<BeforeInstallPromptEvent | null>(null);
	let standalone = $state(false);

	const joinModeAvailable = $derived(!activeGuest);
	const effectiveActionMode = $derived(joinModeAvailable ? actionMode : 'host');
	const showActionCard = $derived(
		!checkingSession && !(activeGuest && (activeTv || activeHost))
	);
	const compactLandingQuery =
		'(max-width: 640px), (max-width: 950px) and (max-height: 520px) and (orientation: landscape)';
	let compactLanding = $state(
		typeof window !== 'undefined' && window.matchMedia(compactLandingQuery).matches
	);

	onMount(() => {
		const query = window.matchMedia(compactLandingQuery);
		const sync = () => (compactLanding = query.matches);
		sync();
		if (typeof query.addEventListener === 'function') {
			query.addEventListener('change', sync);
		} else if (typeof query.addListener === 'function') {
			query.addListener(sync);
		}
		return () => {
			if (typeof query.removeEventListener === 'function') {
				query.removeEventListener('change', sync);
			} else if (typeof query.removeListener === 'function') {
				query.removeListener(sync);
			}
		};
	});

	function toggleActionMode() {
		if (!joinModeAvailable) return;
		actionMode = actionMode === 'join' ? 'host' : 'join';
		error = '';
	}

	onMount(() => {
		const syncPrompt = () => {
			const win = window as unknown as {
				__croonqueueInstallPrompt?: BeforeInstallPromptEvent | null;
			};
			installPrompt = win.__croonqueueInstallPrompt ?? null;
		};
		const standaloneQuery = window.matchMedia('(display-mode: standalone)');
		const syncStandalone = () => {
			const nav = navigator as Navigator & { standalone?: boolean };
			standalone = standaloneQuery.matches || nav.standalone === true;
		};
		const onDisplayChange = () => {
			syncStandalone();
			syncPrompt();
		};
		syncStandalone();
		syncPrompt();
		window.addEventListener('croonqueue-install-available', syncPrompt);
		if (typeof standaloneQuery.addEventListener === 'function') {
			standaloneQuery.addEventListener('change', onDisplayChange);
		} else if (typeof standaloneQuery.addListener === 'function') {
			standaloneQuery.addListener(onDisplayChange);
		}
		return () => {
			window.removeEventListener('croonqueue-install-available', syncPrompt);
			if (typeof standaloneQuery.removeEventListener === 'function') {
				standaloneQuery.removeEventListener('change', onDisplayChange);
			} else if (typeof standaloneQuery.removeListener === 'function') {
				standaloneQuery.removeListener(onDisplayChange);
			}
		};
	});

	async function installApp() {
		if (!installPrompt) return;
		const prompt = installPrompt;
		installPrompt = null;
		try {
			await prompt.prompt();
			await prompt.userChoice;
		} catch {
			// The browser can reject if the install prompt is no longer valid.
		}
	}

	onMount(() => {
		try {
			const leftCode = sessionStorage.getItem('croonqueue.leaveNotice');
			if (leftCode) {
				sessionStorage.removeItem('croonqueue.leaveNotice');
				notice = `You left room ${leftCode}.`;
			}
		} catch {
			// ignore storage failures
		}
	});

	onMount(() => {
		const onKeydown = (event: KeyboardEvent) => {
			if (event.defaultPrevented || event.repeat) return;
			if (event.metaKey || event.ctrlKey || event.altKey) return;
			if (event.key.toLowerCase() !== 'f') return;
			if (confirmOpen) return;
			const target = event.target;
			if (target instanceof HTMLElement) {
				if (target.isContentEditable) return;
				const tag = target.tagName;
				if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
			}
			event.preventDefault();
			void toggleFullscreen();
		};
		window.addEventListener('keydown', onKeydown);
		return () => window.removeEventListener('keydown', onKeydown);
	});

	async function toggleFullscreen() {
		const doc = document as Document & {
			webkitFullscreenElement?: Element | null;
			webkitExitFullscreen?: () => Promise<void> | void;
		};
		const root = document.documentElement as HTMLElement & {
			webkitRequestFullscreen?: () => Promise<void> | void;
		};
		try {
			const active = Boolean(document.fullscreenElement || doc.webkitFullscreenElement);
			if (active) {
				if (document.exitFullscreen) await document.exitFullscreen();
				else if (doc.webkitExitFullscreen) await doc.webkitExitFullscreen();
			} else if (document.documentElement.requestFullscreen) {
				await document.documentElement.requestFullscreen();
			} else if (root.webkitRequestFullscreen) {
				await root.webkitRequestFullscreen();
			}
		} catch {
			// Ignore rejected fullscreen requests (e.g. browser gesture policy).
		}
	}

	onMount(() => {
		let cancelled = false;
		const tvSessions = listTvSessions();
		const guestSessions = listGuestSessions();
		const hostSessions = listHostSessions();
		if (!tvSessions.length && !guestSessions.length && !hostSessions.length) return;

		checkingSession = true;

		const validateTv = async () => {
			for (const session of tvSessions) {
				try {
					const state = await getTvState(session.code, session.token);
					if (!cancelled) activeTv = { code: session.code, token: session.token, room: state.room };
					return;
				} catch (err) {
					if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
						clearTvToken(session.code);
					}
				}
			}
		};

		const validateGuest = async () => {
			for (const session of guestSessions) {
				try {
					const room = await getRoom(session.code, session.token);
					if (cancelled) return;
					activeGuest = { code: session.code, token: session.token, room };
					return;
				} catch (err) {
					if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
						clearGuestToken(session.code);
					}
				}
			}
		};

		const validateHost = async () => {
			for (const session of hostSessions) {
				try {
					const state = await getHostState(session.code, session.pin);
					if (cancelled) return;
					activeHost = { code: session.code, pin: session.pin, room: state.room };
					return;
				} catch (err) {
					if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
						clearHostPin(session.code);
					}
				}
			}
		};

		void Promise.all([validateTv(), validateGuest(), validateHost()]).finally(() => {
			if (!cancelled) checkingSession = false;
		});

		return () => {
			cancelled = true;
		};
	});

	function askConfirm(
		title: string,
		message: string,
		confirmLabel: string,
		cancelLabel: string,
		action: () => void | Promise<void>
	) {
		pendingConfirm = { title, message, confirmLabel, cancelLabel, action };
		confirmOpen = true;
	}

	function forgetClosedRoom(closedCode: string) {
		clearRoomSessions(closedCode);
		if (activeTv?.code === closedCode) activeTv = null;
		if (activeGuest?.code === closedCode) activeGuest = null;
		if (activeHost?.code === closedCode) activeHost = null;
	}

	function resumeTvRoom() {
		if (!activeTv) return;
		setTvToken(activeTv.code, activeTv.token);
		void goto(`/tv/${activeTv.code}`);
	}

	function resumeGuestRoom() {
		if (!activeGuest) return;
		setGuestToken(activeGuest.code, activeGuest.token);
		void goto(`/room/${activeGuest.code}`);
	}

	function resumeHostPanel() {
		if (!activeHost) return;
		setHostPin(activeHost.code, activeHost.pin);
		void goto(`/host/${activeHost.code}`);
	}

	async function endTvRoom() {
		if (!activeTv || sessionBusy) return;
		const target = activeTv;
		sessionBusy = true;
		error = '';
		try {
			await closeRoom(target.code, target.token);
			forgetClosedRoom(target.code);
			notice = `Room ${target.code} ended. Guests were disconnected.`;
		} catch (err) {
			if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
				forgetClosedRoom(target.code);
				notice = `Room ${target.code} was already closed.`;
			} else {
				error = err instanceof Error ? err.message : 'Could not end room';
			}
		} finally {
			sessionBusy = false;
		}
	}

	async function endHostRoom() {
		if (!activeHost || sessionBusy) return;
		const target = activeHost;
		sessionBusy = true;
		error = '';
		try {
			await closeRoomWithHostPin(target.code, target.pin);
			forgetClosedRoom(target.code);
			notice = `Room ${target.code} ended. Guests were disconnected.`;
		} catch (err) {
			if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
				forgetClosedRoom(target.code);
				notice = `Room ${target.code} was already closed.`;
			} else {
				error = err instanceof Error ? err.message : 'Could not end room';
			}
		} finally {
			sessionBusy = false;
		}
	}

	async function leaveGuestRoom() {
		if (!activeGuest || sessionBusy) return;
		const target = activeGuest;
		sessionBusy = true;
		error = '';
		try {
			await leaveRoom(target.code, target.token);
			clearGuestToken(target.code);
			activeGuest = null;
			notice = `You left room ${target.code}.`;
		} catch (err) {
			if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
				clearGuestToken(target.code);
				activeGuest = null;
				notice = `Room ${target.code} is no longer active.`;
			} else {
				error = err instanceof Error ? err.message : 'Could not leave room';
			}
		} finally {
			sessionBusy = false;
		}
	}

	async function startRoom() {
		if (creating) return;
		creating = true;
		error = '';
		try {
			const created = await createRoom();
			setTvToken(created.code, created.tv_token);
			await goto(`/tv/${created.code}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not create room';
		} finally {
			creating = false;
		}
	}

	function cleanedCode(): string {
		return formatRoomCodeInput(code);
	}

	function joinAsGuest() {
		const value = cleanedCode();
		if (value.length !== 6) {
			error = 'Enter the 6-character room code';
			return;
		}
		error = '';
		goto(`/join/${value}`);
	}

	function openHost() {
		const value = cleanedCode();
		if (value.length !== 6) {
			error = 'Enter the 6-character room code';
			return;
		}
		error = '';
		goto(`/host/${value}`);
	}

	function onCodeInput(event: Event) {
		const target = event.currentTarget as HTMLInputElement;
		code = formatRoomCodeInput(target.value);
	}
</script>

<svelte:head><title>CroonQueue — Karaoke from any screen</title></svelte:head>

<main class="landing">
	<div class="landing-layout">
		<section class="landing-hero">
			<a class="logo-halo" href="/" aria-label="CroonQueue home">
				<img class="logo" src="/app-logo-light.png" alt="" />
			</a>
			<h1 class="sr-only">CroonQueue — Karaoke from any screen</h1>
			<p>Turn any screen into a karaoke party. Queue songs from your phone, sing along on the big screen.</p>
			<div class="landing-badges">
				<span class="feature-chip"><Icon name="tv" size={14} /> Big-screen player</span>
				<span class="feature-chip"><Icon name="mic" size={14} /> Phone remote</span>
				<span class="feature-chip"><Icon name="sparkles" size={14} /> Ad-free when available</span>
			</div>
		</section>

		<section class="landing-actions" aria-label="Start or join a room">
			{#if notice}
				<div class="notice-box small" role="status">{notice}</div>
			{/if}

			{#if activeTv}
				<div class="card landing-resume-card stack">
					<div class="row spread">
						<span class="resume-card-type">
							<span class="resume-icon"><Icon name="tv" size={17} /></span>
							<span class="eyebrow">Big screen / TV</span>
						</span>
						<span class="pill green"><span class="pulse-dot"></span> Active</span>
					</div>
					<div>
						<h2>Room <span class="code-text">{activeTv.code}</span></h2>
						<div class="small muted">
							{activeTv.room.guest_count}/{activeTv.room.max_guests} guests connected · TV session saved on
							this browser
						</div>
					</div>
					<button class="btn btn-primary btn-block btn-large icon-label" onclick={resumeTvRoom}>
						<Icon name="tv" size={18} /> Resume TV room
					</button>
					<button
						class="btn btn-danger btn-block icon-label"
						onclick={() =>
							askConfirm(
								'End this room?',
								`End room ${activeTv?.code ?? ''}? Guests on their phones will be disconnected.`,
								'End room',
								'Keep room',
								endTvRoom
							)}
						disabled={sessionBusy}
					>
						<Icon name="trash" size={15} /> End room
					</button>
				</div>
			{/if}

			{#if activeHost}
				<div class="card landing-resume-card host-card stack">
					<div class="row spread">
						<span class="resume-card-type">
							<span class="resume-icon"><Icon name="settings" size={16} /></span>
							<span class="eyebrow">Host panel</span>
						</span>
						<span class="pill green"><span class="pulse-dot"></span> Active</span>
					</div>
					<div>
						<h2>Room <span class="code-text">{activeHost.code}</span></h2>
						<div class="small muted">
							{activeHost.room.guest_count}/{activeHost.room.max_guests} guests connected · Host PIN saved on
							this browser
						</div>
					</div>
					<button class="btn btn-primary btn-block btn-large icon-label" onclick={resumeHostPanel}>
						<Icon name="settings" size={17} /> Resume host panel
					</button>
					<button
						class="btn btn-danger btn-block icon-label"
						onclick={() =>
							askConfirm(
								'End this room?',
								`End room ${activeHost?.code ?? ''}? Guests on their phones and the TV will be disconnected.`,
								'End room',
								'Keep room',
								endHostRoom
							)}
						disabled={sessionBusy}
					>
						<Icon name="trash" size={15} /> End room
					</button>
				</div>
			{/if}

			{#if activeGuest}
				<div class="card landing-resume-card guest-card stack">
					<div class="row spread">
						<span class="resume-card-type">
							<span class="resume-icon"><Icon name="mic" size={17} /></span>
							<span class="eyebrow">Guest remote</span>
						</span>
						<span class="pill green"><span class="pulse-dot"></span> Active</span>
					</div>
					<div>
						<h2>Room <span class="code-text">{activeGuest.code}</span></h2>
						<div class="small muted">
							{activeGuest.room.guest_count}/{activeGuest.room.max_guests} guests connected · Joined as guest on
							this browser
						</div>
					</div>
					<button class="btn btn-primary btn-block btn-large icon-label" onclick={resumeGuestRoom}>
						<Icon name="mic" size={17} /> Resume guest remote
					</button>
					<button
						class="btn btn-danger btn-block icon-label"
						onclick={() =>
							askConfirm(
								'Leave this room?',
								`Leave room ${activeGuest?.code ?? ''}? You will need the room code to rejoin.`,
								'Leave room',
								'Stay',
								leaveGuestRoom
							)}
						disabled={sessionBusy}
					>
						<Icon name="logout" size={15} /> Leave room
					</button>
				</div>
			{/if}

			{#if compactLanding}
				{#if checkingSession}
					<div class="card landing-start-card empty">
						<span class="spinner"></span> Checking active sessions…
					</div>
				{:else if showActionCard}
					<div class="card landing-action-card stack" class:host-mode={effectiveActionMode === 'host'}>
						<div class="action-card-head">
							{#if effectiveActionMode === 'join'}
								<div class="action-card-title-row">
									<span class="action-card-icon"><Icon name="mic" size={18} /></span>
									<h2 class="action-card-title">Join a room</h2>
								</div>
							{:else}
								<div class="action-card-title-row">
									<span class="action-card-icon host"><Icon name="tv" size={20} /></span>
									<div class="action-card-host-copy">
										<div class="action-card-title host">Mobile/TV</div>
										<h2 class="action-card-host-heading">Host the party</h2>
									</div>
								</div>
							{/if}
							{#if joinModeAvailable}
								<button
									type="button"
									class="action-mode-switch"
									class:host={effectiveActionMode === 'host'}
									onclick={toggleActionMode}
									aria-label={effectiveActionMode === 'join'
										? 'Switch to hosting a room'
										: 'Switch to joining a room'}
									title={effectiveActionMode === 'join'
										? 'Switch to Host a room'
										: 'Switch to Join a room'}
								>
									<Icon name="swap" size={18} />
								</button>
							{/if}
						</div>

						{#if effectiveActionMode === 'join'}
							<form
								class="action-panel"
								onsubmit={(event) => {
									event.preventDefault();
									joinAsGuest();
								}}
							>
								<label class="action-field-label" for="landing-room-code">
									6-character room code
								</label>
								<input
									id="landing-room-code"
									class="input code-input"
									value={code}
									oninput={onCodeInput}
									placeholder="ABC123"
									maxlength="6"
									autocapitalize="characters"
									autocomplete="off"
									enterkeyhint="go"
									spellcheck="false"
									aria-label="Room code"
								/>
								<div class="tiny muted">Enter the code shown on the TV.</div>
								<div class="action-button-row">
									<button
										type="submit"
										class="btn btn-primary grow icon-label"
										disabled={code.length !== 6}
									>
										<Icon name="mic" size={16} /> Join as guest
									</button>
									<button
										type="button"
										class="btn grow icon-label"
										onclick={openHost}
										disabled={code.length !== 6}
									>
										<Icon name="settings" size={16} /> Host panel
									</button>
								</div>
							</form>
						{:else if activeTv}
							<div class="action-panel">
								<button
									type="button"
									class="btn btn-primary btn-block btn-large icon-label"
									onclick={resumeTvRoom}
								>
									<Icon name="tv" size={18} /> Resume active room
								</button>
								<div class="small muted">
									Room {activeTv.code} is already active on this browser. End it above to start
									another room.
								</div>
							</div>
						{:else if activeHost}
							<div class="action-panel">
								<button
									type="button"
									class="btn btn-primary btn-block btn-large icon-label"
									onclick={resumeHostPanel}
								>
									<Icon name="settings" size={18} /> Resume active room
								</button>
								<div class="small muted">
									Room {activeHost.code} is already active on this browser. End it above to start
									another room.
								</div>
							</div>
						{:else}
							<div class="action-panel">
								<button
									type="button"
									class="btn btn-primary btn-block btn-large icon-label"
									onclick={startRoom}
									disabled={creating}
								>
									{#if creating}<span class="spinner"></span> Starting room…{:else}
										<Icon name="tv" size={18} /> Start a karaoke room
									{/if}
								</button>
								<div class="small muted">
									Creates a room on this browser, shows a QR code for guests, and plays karaoke
									videos directly on this screen.
								</div>
							</div>
						{/if}
					</div>
				{/if}
			{:else}
				{#if !activeTv && !activeHost}
					{#if checkingSession}
						<div class="card landing-start-card empty">
							<span class="spinner"></span> Checking active sessions…
						</div>
					{:else}
						<div class="card landing-start-card stack">
							<div class="start-card-head">
								<span class="feature-icon"><Icon name="tv" size={21} /></span>
								<div>
									<div class="eyebrow">Big screen / TV</div>
									<h2>Host the party</h2>
								</div>
							</div>
							<button
								class="btn btn-primary btn-block btn-large"
								onclick={startRoom}
								disabled={creating}
							>
								{#if creating}<span class="spinner"></span> Starting room…{:else}
									<Icon name="tv" size={18} /> Start a karaoke room
								{/if}
							</button>
							<div class="small muted">
								Creates a room on this browser, shows a QR code for guests, and plays karaoke videos
								directly on the big screen.
							</div>
						</div>
					{/if}
				{/if}

				{#if !checkingSession && !activeTv && !activeHost && !activeGuest}
					<div class="divider">or use a room code</div>

					<div class="card stack">
						<div class="row spread">
							<span class="resume-card-type">
								<span class="resume-icon guest-card-icon"><Icon name="mic" size={17} /></span>
								<span class="eyebrow">Join a room</span>
							</span>
							<span class="tiny muted">6-character code</span>
						</div>
						<input
							class="input code-input"
							value={code}
							oninput={onCodeInput}
							placeholder="ABC123"
							maxlength="6"
							autocapitalize="characters"
							autocomplete="off"
							enterkeyhint="go"
							spellcheck="false"
							aria-label="Room code"
						/>
						<div class="tiny muted">Enter the room code shown on the big screen.</div>
						<div class="row">
							<button
								class="btn btn-primary grow icon-label"
								onclick={joinAsGuest}
								disabled={code.length !== 6}
							>
								<Icon name="mic" size={16} /> Join as guest
							</button>
							<button class="btn grow icon-label" onclick={openHost} disabled={code.length !== 6}>
								<Icon name="settings" size={16} /> Host panel
							</button>
						</div>
					</div>
				{/if}
			{/if}

			{#if error}
				<div class="error-box" role="alert">{error}</div>
			{/if}
		</section>
	</div>

	<div class="landing-footer tiny muted">
		{#if installPrompt && !standalone}
			<button class="btn btn-small btn-ghost icon-label" onclick={installApp}>
				<Icon name="download" size={14} /> Install app
			</button>
		{/if}
		<span>Install optional · Works on phones, tablets, laptops &amp; TV browsers</span>
	</div>

	<ConfirmDialog
		bind:open={confirmOpen}
		title={pendingConfirm?.title ?? ''}
		message={pendingConfirm?.message ?? ''}
		confirmLabel={pendingConfirm?.confirmLabel ?? 'Confirm'}
		cancelLabel={pendingConfirm?.cancelLabel ?? 'Cancel'}
		danger={true}
		onconfirm={() => {
			const action = pendingConfirm?.action;
			pendingConfirm = null;
			if (action) void action();
		}}
		oncancel={() => (pendingConfirm = null)}
	/>
</main>
