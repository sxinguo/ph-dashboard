const core = require('../lib/core');

module.exports = async (req, res) => {
  try {
    const limit = req.query && req.query.limit ? Number(req.query.limit) : 20;
    const jobs = await core.listJobs(limit);
    res.status(200).json({ ok: true, jobs });
  } catch (err) {
    res.status(500).json({ ok: false, error: err.message });
  }
};
