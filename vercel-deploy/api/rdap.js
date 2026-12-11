const core = require('../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'POST only' });
  try {
    const domain = String((req.body || {}).domain || '').trim();
    if (!domain) return res.status(400).json({ ok: false, error: 'domain 不能为空' });
    const result = await core.refreshRdap(domain);
    res.status(200).json({ ok: true, result });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
};
