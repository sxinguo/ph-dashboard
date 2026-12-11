const core = require('../lib/core');

module.exports = async (req, res) => {
  try {
    if (req.method === 'GET') {
      const settings = await core.getSettings();
      return res.status(200).json({ ok: true, settings });
    }
    if (req.method === 'POST') {
      const settings = await core.saveSettings(req.body || {});
      return res.status(200).json({ ok: true, settings });
    }
    res.status(405).json({ ok: false, error: 'GET/POST only' });
  } catch (err) {
    res.status(400).json({ ok: false, error: err.message });
  }
};
