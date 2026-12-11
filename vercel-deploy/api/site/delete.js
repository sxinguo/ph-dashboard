const core = require('../../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'POST only' });
  try {
    const domain = String((req.body || {}).domain || '').trim();
    if (!domain) return res.status(400).json({ ok: false, error: 'domain 不能为空' });
    const removed = await core.deleteSite(domain);
    if (!removed) return res.status(404).json({ ok: false, error: '站点不存在' });
    res.status(200).json({ ok: true, domain });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
};
