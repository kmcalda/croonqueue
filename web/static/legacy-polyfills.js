/*
 * Classic (ES5) compatibility polyfills for older smart-TV browsers
 * (LG webOS Chromium engines). Loaded synchronously from app.html before
 * the SvelteKit module bundle so runtime APIs exist before app startup.
 */
(function () {
	var w = typeof window !== 'undefined' ? window : this;
	var d = typeof document !== 'undefined' ? document : null;

	function define(obj, key, value) {
		if (!obj || typeof obj[key] !== 'undefined') return;
		try {
			Object.defineProperty(obj, key, { value: value, configurable: true, writable: true });
		} catch (e) {
			obj[key] = value;
		}
	}

	// --- Object helpers (Chrome 54+/73+/93+) ---
	if (typeof Object.entries !== 'function') {
		define(Object, 'entries', function (obj) {
			var result = [];
			if (obj == null) throw new TypeError('Cannot convert undefined or null to object');
			for (var key in obj) {
				if (Object.prototype.hasOwnProperty.call(obj, key)) result.push([key, obj[key]]);
			}
			return result;
		});
	}
	if (typeof Object.values !== 'function') {
		define(Object, 'values', function (obj) {
			var result = [];
			if (obj == null) throw new TypeError('Cannot convert undefined or null to object');
			for (var key in obj) {
				if (Object.prototype.hasOwnProperty.call(obj, key)) result.push(obj[key]);
			}
			return result;
		});
	}
	if (typeof Object.fromEntries !== 'function') {
		define(Object, 'fromEntries', function (iterable) {
			var result = {};
			if (!iterable) return result;
			if (typeof iterable.forEach === 'function') {
				iterable.forEach(function (entry) {
					result[entry[0]] = entry[1];
				});
			} else {
				var list = Array.from(iterable);
				for (var i = 0; i < list.length; i += 1) result[list[i][0]] = list[i][1];
			}
			return result;
		});
	}
	if (typeof Object.hasOwn !== 'function') {
		define(Object, 'hasOwn', function (obj, key) {
			if (obj == null) throw new TypeError('Cannot convert undefined or null to object');
			return Object.prototype.hasOwnProperty.call(Object(obj), key);
		});
	}

	// --- String helpers (Chrome 57+/85+) ---
	if (typeof String.prototype.padStart !== 'function') {
		define(String.prototype, 'padStart', function (targetLength, padString) {
			var str = String(this);
			targetLength = Number(targetLength) || 0;
			padString = typeof padString === 'undefined' ? ' ' : String(padString);
			if (str.length >= targetLength || !padString) return str;
			var padding = '';
			var needed = targetLength - str.length;
			while (padding.length < needed) padding += padString;
			return padding.slice(0, needed) + str;
		});
	}
	if (typeof String.prototype.padEnd !== 'function') {
		define(String.prototype, 'padEnd', function (targetLength, padString) {
			var str = String(this);
			targetLength = Number(targetLength) || 0;
			padString = typeof padString === 'undefined' ? ' ' : String(padString);
			if (str.length >= targetLength || !padString) return str;
			var padding = '';
			var needed = targetLength - str.length;
			while (padding.length < needed) padding += padString;
			return str + padding.slice(0, needed);
		});
	}
	if (typeof String.prototype.replaceAll !== 'function') {
		define(String.prototype, 'replaceAll', function (searchValue, replaceValue) {
			if (searchValue instanceof RegExp) {
				if (!searchValue.global) {
					throw new TypeError('replaceAll must be called with a global RegExp');
				}
				return String(this).replace(searchValue, replaceValue);
			}
			var str = String(this);
			var search = String(searchValue);
			if (search === '') {
				var chars = str.split('');
				var out = '';
				for (var i = 0; i <= chars.length; i += 1) {
					if (typeof replaceValue === 'function') out += String(replaceValue('', i, str));
					else out += String(replaceValue).replace(/\$&/g, '');
					if (i < chars.length) out += chars[i];
				}
				return out;
			}
			var result = '';
			var from = 0;
			var index;
			while ((index = str.indexOf(search, from)) !== -1) {
				result += str.slice(from, index);
				if (typeof replaceValue === 'function') {
					result += String(replaceValue(search, index, str));
				} else {
					result += String(replaceValue).replace(/\$\$/g, '\u0001').replace(/\$&/g, search).replace(/\u0001/g, '$');
				}
				from = index + search.length;
			}
			return result + str.slice(from);
		});
	}

	// --- Array helpers (Chrome 45+/92+) ---
	if (typeof Array.prototype.at !== 'function') {
		define(Array.prototype, 'at', function (index) {
			var length = this.length;
			var relative = Math.trunc(Number(index)) || 0;
			var actual = relative < 0 ? length + relative : relative;
			if (actual < 0 || actual >= length) return undefined;
			return this[actual];
		});
	}
	if (typeof Array.prototype.findLast !== 'function') {
		define(Array.prototype, 'findLast', function (predicate, thisArg) {
			for (var i = this.length - 1; i >= 0; i -= 1) {
				if (predicate.call(thisArg, this[i], i, this)) return this[i];
			}
			return undefined;
		});
	}
	if (typeof Array.prototype.findLastIndex !== 'function') {
		define(Array.prototype, 'findLastIndex', function (predicate, thisArg) {
			for (var i = this.length - 1; i >= 0; i -= 1) {
				if (predicate.call(thisArg, this[i], i, this)) return i;
			}
			return -1;
		});
	}
	if (typeof Array.prototype.flat !== 'function') {
		define(Array.prototype, 'flat', function (depth) {
			var result = [];
			var maxDepth = typeof depth === 'undefined' ? 1 : Number(depth);
			(function flatten(list, level) {
				for (var i = 0; i < list.length; i += 1) {
					var value = list[i];
					if (Array.isArray(value) && level > 0) flatten(value, level - 1);
					else result.push(value);
				}
			})(this, maxDepth);
			return result;
		});
	}
	if (typeof Array.prototype.flatMap !== 'function') {
		define(Array.prototype, 'flatMap', function (callback, thisArg) {
			var result = [];
			for (var i = 0; i < this.length; i += 1) {
				var value = callback.call(thisArg, this[i], i, this);
				if (Array.isArray(value)) {
					for (var j = 0; j < value.length; j += 1) result.push(value[j]);
				} else {
					result.push(value);
				}
			}
			return result;
		});
	}

	// --- Promise helpers (Chrome 63+/85+) ---
	if (typeof Promise.prototype.finally !== 'function') {
		define(Promise.prototype, 'finally', function (onFinally) {
			var handler = typeof onFinally === 'function' ? onFinally : function () {};
			return this.then(
				function (value) {
					return Promise.resolve(handler()).then(function () {
						return value;
					});
				},
				function (reason) {
					return Promise.resolve(handler()).then(function () {
						throw reason;
					});
				}
			);
		});
	}
	if (typeof Promise.allSettled !== 'function') {
		define(Promise, 'allSettled', function (iterable) {
			var list = Array.from(iterable || []);
			return Promise.all(
				list.map(function (item) {
					return Promise.resolve(item).then(
						function (value) {
							return { status: 'fulfilled', value: value };
						},
						function (reason) {
							return { status: 'rejected', reason: reason };
						}
					);
				})
			);
		});
	}
	if (typeof Promise.any !== 'function') {
		define(Promise, 'any', function (iterable) {
			var list = Array.from(iterable || []);
			if (!list.length) {
				return Promise.reject(new Error('All promises were rejected'));
			}
			return new Promise(function (resolve, reject) {
				var remaining = list.length;
				var errors = new Array(list.length);
				list.forEach(function (item, index) {
					Promise.resolve(item).then(resolve, function (reason) {
						errors[index] = reason;
						remaining -= 1;
						if (remaining === 0) {
							var error = new Error('All promises were rejected');
							error.name = 'AggregateError';
							error.errors = errors;
							reject(error);
						}
					});
				});
			});
		});
	}

	// --- Scheduling / globals (Chrome 66+/71+) ---
	if (typeof w.globalThis === 'undefined') {
		w.globalThis = w;
	}
	if (typeof w.queueMicrotask !== 'function') {
		w.queueMicrotask = function (callback) {
			Promise.resolve()
				.then(function () {
					callback();
				})
				.catch(function (error) {
					setTimeout(function () {
						throw error;
					}, 0);
				});
		};
	}

	// --- AbortSignal.timeout (Chrome 103+) ---
	// SvelteKit's resolver fetches pass AbortSignal.timeout() as fetch signal.
	if (typeof w.AbortSignal === 'undefined') {
		w.AbortSignal = {};
	}
	if (typeof w.AbortSignal.timeout !== 'function') {
		w.AbortSignal.timeout = function (milliseconds) {
			if (typeof w.AbortController === 'undefined') return undefined;
			var controller = new w.AbortController();
			setTimeout(function () {
				try {
					controller.abort();
				} catch (e) {
					/* ignore */
				}
			}, Number(milliseconds) || 0);
			return controller.signal;
		};
	}

	// --- DOM helpers (Chrome 54+/86+) ---
	if (w.Element && typeof w.Element.prototype.replaceChildren !== 'function') {
		var replaceChildren = function () {
			while (this.firstChild) this.removeChild(this.firstChild);
			for (var i = 0; i < arguments.length; i += 1) {
				var node = arguments[i];
				this.appendChild(typeof node === 'string' ? d.createTextNode(node) : node);
			}
		};
		define(w.Element.prototype, 'replaceChildren', replaceChildren);
		if (w.DocumentFragment) define(w.DocumentFragment.prototype, 'replaceChildren', replaceChildren);
		if (w.Document && w.Document.prototype) define(w.Document.prototype, 'replaceChildren', replaceChildren);
	}
	if (w.Element && typeof w.Element.prototype.append !== 'function') {
		define(w.Element.prototype, 'append', function () {
			for (var i = 0; i < arguments.length; i += 1) {
				var node = arguments[i];
				this.appendChild(typeof node === 'string' ? d.createTextNode(node) : node);
			}
		});
	}
	if (w.Element && typeof w.Element.prototype.prepend !== 'function') {
		define(w.Element.prototype, 'prepend', function () {
			var first = this.firstChild;
			for (var i = 0; i < arguments.length; i += 1) {
				var node = arguments[i];
				this.insertBefore(typeof node === 'string' ? d.createTextNode(node) : node, first);
			}
		});
	}

	// --- ResizeObserver fallback (Chrome 64+) ---
	if (typeof w.ResizeObserver === 'undefined') {
		var ResizeObserverPolyfill = function (callback) {
			this._callback = callback;
			this._targets = [];
			this._scheduled = false;
			var self = this;
			this._onResize = function () {
				self._schedule();
			};
			w.addEventListener('resize', this._onResize);
		};
		ResizeObserverPolyfill.prototype._schedule = function () {
			var self = this;
			if (this._scheduled) return;
			this._scheduled = true;
			setTimeout(function () {
				self._scheduled = false;
				self._trigger();
			}, 50);
		};
		ResizeObserverPolyfill.prototype._trigger = function () {
			if (!this._targets.length || typeof this._callback !== 'function') return;
			var entries = [];
			for (var i = 0; i < this._targets.length; i += 1) {
				var target = this._targets[i];
				var rect;
				try {
					rect = target.getBoundingClientRect();
				} catch (e) {
					rect = { width: 0, height: 0 };
				}
				entries.push({
					target: target,
					contentRect: rect,
					borderBoxSize: [{ inlineSize: rect.width, blockSize: rect.height }],
					contentBoxSize: [{ inlineSize: rect.width, blockSize: rect.height }]
				});
			}
			this._callback(entries, this);
		};
		ResizeObserverPolyfill.prototype.observe = function (target) {
			if (!target || this._targets.indexOf(target) !== -1) return;
			this._targets.push(target);
			this._schedule();
		};
		ResizeObserverPolyfill.prototype.unobserve = function (target) {
			var index = this._targets.indexOf(target);
			if (index !== -1) this._targets.splice(index, 1);
		};
		ResizeObserverPolyfill.prototype.disconnect = function () {
			this._targets = [];
			w.removeEventListener('resize', this._onResize);
		};
		w.ResizeObserver = ResizeObserverPolyfill;
	}

	// --- IntersectionObserver fallback (Chrome 51+) ---
	if (typeof w.IntersectionObserver === 'undefined') {
		var IntersectionObserverPolyfill = function (callback, options) {
			this._callback = callback;
			this._rootMargin = 260;
			if (options && typeof options.rootMargin === 'string') {
				var parsed = parseInt(options.rootMargin, 10);
				if (!isNaN(parsed)) this._rootMargin = parsed;
			}
			this._targets = [];
			this._scheduled = false;
			var self = this;
			this._onScroll = function () {
				self._schedule();
			};
			w.addEventListener('scroll', this._onScroll, true);
			w.addEventListener('resize', this._onScroll);
		};
		IntersectionObserverPolyfill.prototype._schedule = function () {
			var self = this;
			if (this._scheduled) return;
			this._scheduled = true;
			setTimeout(function () {
				self._scheduled = false;
				self._check();
			}, 80);
		};
		IntersectionObserverPolyfill.prototype._check = function () {
			if (!this._targets.length || typeof this._callback !== 'function') return;
			var entries = [];
			var viewportHeight = w.innerHeight || (d.documentElement && d.documentElement.clientHeight) || 0;
			for (var i = 0; i < this._targets.length; i += 1) {
				var target = this._targets[i];
				var rect;
				try {
					rect = target.getBoundingClientRect();
				} catch (e) {
					continue;
				}
				var isIntersecting =
					rect.top <= viewportHeight + this._rootMargin && rect.bottom >= -this._rootMargin;
				entries.push({
					target: target,
					isIntersecting: isIntersecting,
					intersectionRatio: isIntersecting ? 1 : 0,
					boundingClientRect: rect
				});
			}
			if (entries.length) this._callback(entries, this);
		};
		IntersectionObserverPolyfill.prototype.observe = function (target) {
			if (!target || this._targets.indexOf(target) !== -1) return;
			this._targets.push(target);
			this._schedule();
		};
		IntersectionObserverPolyfill.prototype.unobserve = function (target) {
			var index = this._targets.indexOf(target);
			if (index !== -1) this._targets.splice(index, 1);
		};
		IntersectionObserverPolyfill.prototype.disconnect = function () {
			this._targets = [];
			w.removeEventListener('scroll', this._onScroll, true);
			w.removeEventListener('resize', this._onScroll);
		};
		w.IntersectionObserver = IntersectionObserverPolyfill;
	}

	// --- CSS feature classes for fallback rules in app.css ---
	if (d && d.documentElement) {
		var supports = function (property, value) {
			try {
				if (!w.CSS || !w.CSS.supports) return false;
				if (arguments.length < 2) return !!w.CSS.supports(property);
				return !!w.CSS.supports(property, value);
			} catch (e) {
				return false;
			}
		};
		if (!supports('inset', '0')) {
			d.documentElement.className += ' legacy-layout';
		}
		if (!supports('selector(:has(*))')) {
			d.documentElement.className += ' legacy-no-has';
		}
	}
})();
