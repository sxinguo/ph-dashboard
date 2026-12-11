const core = require('../../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'POST only' });
  try {
    const body = req.body || {};
    const phKey = String(body.ph_key || '').trim();
    const value = String(body.value || '').trim();
    if (!phKey) return res.status(400).json({ ok: false, error: 'ph_key 不能为空' });
    if (!value) return res.status(400).json({ ok: false, error: '域名不能为空' });
    const result = await core.setProductDomain(phKey, value);
    res.status(200).json({ ok: true, result: { registrable: result.domain, domain: result.domain } });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
};
