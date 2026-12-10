"""A neutralized copy of the database must not reach Rithum."""

import base64

from odoo.modules.neutralize import get_neutralization_queries
from odoo.tests.common import TransactionCase

from odoo.addons.integration_queue_job.job import identity_exact


class TestNeutralize(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env.ref("edi_rithum.rithum_backend")
        storage = cls.env["fs.storage"].create(
            {"name": "Rithum production", "protocol": "odoofs", "code": "rithumprod"}
        )
        cls.backend.storage_id = storage
        cls.record = cls.backend.create_record(
            "rithum_997_out", {"exchange_file": base64.b64encode(b"ISA")}
        )

    def _job(self, method):
        delayed = self.record.with_delay(identity_key=identity_exact)
        getattr(delayed, method)()
        return self.env["queue.job"].search(
            [("method_name", "=", method), ("state", "=", "pending")],
            order="id desc",
            limit=1,
        )

    def _neutralize(self):
        self.env.flush_all()
        for query in get_neutralization_queries(["edi_x12", "edi_rithum"]):
            self.env.cr.execute(query)
        self.env.invalidate_all()

    def test_queued_uploads_and_downloads_are_cancelled(self):
        send = self._job("x12_send_job")
        receive = self._job("x12_receive_process_job")
        other = self._job("x12_acknowledge")
        self._neutralize()
        self.assertEqual(send.state, "cancelled")
        self.assertTrue(send.date_cancelled)
        self.assertEqual(receive.state, "cancelled")
        self.assertEqual(other.state, "pending")

    def test_finished_jobs_keep_their_state(self):
        done = self._job("x12_send_job")
        done.state = "done"
        self._neutralize()
        self.assertEqual(done.state, "done")

    def test_the_x12_backend_loses_its_storage(self):
        self._neutralize()
        self.assertFalse(self.backend.storage_id)
