const core = require('../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'POST only' });
  try {
    const texts = (req.body || {}).texts;
    if (!Array.isArray(texts)) return res.status(400).json({ ok: false, error: 'texts 需要是数组' });
    const result = await core.translateTexts(texts);
    res.status(200).json({ ok: true, ...result });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
};
