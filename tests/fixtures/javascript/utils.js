// Fixture: utils.js — CJS require + TypeScript-style destructured imports

const path = require('path');
const { EventEmitter } = require('events');

// ── Simple function ──────────────────────────────────────────────────────────

function validate(value) {
    if (!value) throw new Error(`Invalid value: ${value}`);
    return value;
}

// ── Arrow with default param ─────────────────────────────────────────────────

const formatCurrency = (amount, currency = 'USD') => {
    return `${currency} ${amount.toFixed(2)}`;
};

// ── Generator function ───────────────────────────────────────────────────────

function* idGenerator(prefix = 'txn') {
    let i = 0;
    while (true) {
        yield `${prefix}_${i++}`;
    }
}

// ── Nested arrow function ────────────────────────────────────────────────────

const withRetry = (fn, maxAttempts = 3) => {
    return async (...args) => {
        for (let i = 0; i < maxAttempts; i++) {
            try {
                return await fn(...args);
            } catch (err) {
                if (i === maxAttempts - 1) throw err;
            }
        }
    };
};

module.exports = { validate, formatCurrency, idGenerator, withRetry };
