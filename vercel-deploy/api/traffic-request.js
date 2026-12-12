const core = require('../lib/core');

module.exports = async (req, res) => {
  try {
    if (req.method === 'GET') {
      const domain = String((req.query || {}).domain || '').trim();
      if (!domain) return res.status(400).json({ ok: false, error: 'domain 不能为空' });
      const request = await core.getTrafficRequest(domain);
      return res.status(200).json({ ok: true, request });
    }
    if (req.method !== 'POST') {
      return res.status(405).json({ ok: false, error: 'GET/POST only' });
    }
    const domain = String((req.body || {}).domain || '').trim();
    if (!domain) return res.status(400).json({ ok: false, error: 'domain 不能为空' });
    const result = await core.requestTraffic(domain);
    res.status(200).json({ ok: true, ...result });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
};
