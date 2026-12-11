const core = require('../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'POST only' });
  try {
    const detail = await core.saveSite(req.body || {});
    res.status(200).json({ ok: true, detail });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
};
