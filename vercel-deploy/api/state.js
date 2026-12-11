const core = require('../lib/core');

module.exports = async (req, res) => {
  try {
    const day = req.query && req.query.day ? String(req.query.day) : undefined;
    const state = await core.buildState(day);
    res.setHeader('Cache-Control', 'no-store');
    res.status(200).json(state);
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
};
