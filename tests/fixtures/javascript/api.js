// Fixture: payments/api.js
// Tests: ESM imports, arrow functions, class methods, async, destructuring

import { validate } from './utils.js';
import axios from 'axios';
import * as config from '../config.js';

// ── Arrow function (named via const) ────────────────────────────────────────

const parseAmount = (raw) => {
    const cleaned = raw.trim().replace(/^[$£€]/, '');
    return parseFloat(cleaned);
};

// ── Async arrow function ─────────────────────────────────────────────────────

const fetchExchangeRate = async (from, to) => {
    const url = config.EXCHANGE_RATE_URL;
    const response = await axios.get(url, { params: { from, to } });
    return response.data.rate;
};

// ── Class with methods ───────────────────────────────────────────────────────

class PaymentAPI {
    constructor(baseUrl, apiKey) {
        this.baseUrl = baseUrl;
        this.apiKey = apiKey;
    }

    async chargeCard(amount, cardToken) {
        const validAmount = validate(amount);
        const payload = this._buildPayload('charge', validAmount, cardToken);
        const response = await axios.post(`${this.baseUrl}/charge`, payload);
        return response.data;
    }

    refund(transactionId, amount = null) {
        return this._buildPayload('refund', transactionId, amount);
    }

    _buildPayload(action, ...args) {
        return { action, args, key: this.apiKey };
    }
}

// ── Named export ─────────────────────────────────────────────────────────────

export function processBatch(transactions) {
    return transactions.map(txn => {
        const amount = parseAmount(txn.amount);
        return { id: txn.id, amount };
    });
}

// ── Default export ────────────────────────────────────────────────────────────

export default PaymentAPI;
