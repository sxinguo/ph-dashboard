const core = require('../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'POST only' });
  try {
    const phKey = String((req.body || {}).ph_key || '').trim();
    if (!phKey) return res.status(400).json({ ok: false, error: 'ph_key 不能为空' });
    const result = await core.addCandidate(phKey);
    res.status(200).json({ ok: true, ...result });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
};
