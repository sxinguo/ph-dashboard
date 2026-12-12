const core = require('../lib/core');

module.exports = async (req, res) => {
  if (req.method !== 'GET') {
    return res.status(405).json({ ok: false, error: '线上只读，设置请在本机修改' });
  }
  try {
    const settings = await core.getSettings();
    res.status(200).json({ ok: true, settings });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
};
