"""The inbox scan makes records only of the types that download their files."""

from unittest import mock

from odoo.tests.common import TransactionCase

LIST_FILES = "odoo.addons.edi_storage_oca.utils.list_files"
FILE_NAME = "1000000001.md5d41d8cd98f00b204e9800998ecf8427e.intchg"


class TestStorageScan(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env.ref("edi_rithum.rithum_backend")
        storage = cls.env["fs.storage"].create(
            {"name": "Rithum test storage", "protocol": "odoofs", "code": "rithumtest"}
        )
        cls.backend.write({"storage_id": storage.id, "input_dir_pending": "in"})
        # With no pattern, the scan takes every file of the folder: the case where
        # a record of each input type would be made for each file.
        cls.env.ref("edi_rithum.rithum_in").exchange_filename_pattern = False
        # Made by processing another record, like the orders split from a file.
        cls.made_type = cls.env["edi.exchange.type"].create(
            {
                "name": "Split order",
                "code": "rithum_test_split_in",
                "backend_type_id": cls.backend.backend_type_id.id,
                "backend_id": cls.backend.id,
                "direction": "input",
                "exchange_filename_pattern": False,
                "process_model_id": cls.env.ref(
                    "edi_x12.model_edi_x12_handler_process"
                ).id,
            }
        )

    def _scan(self):
        with mock.patch(LIST_FILES, return_value=[f"in/{FILE_NAME}"]):
            self.backend._storage_check_pending_input()
        return self.env["edi.exchange.record"].search(
            [("exchange_filename", "=", FILE_NAME)]
        )

    def test_a_file_gets_a_record_of_the_downloading_type_only(self):
        records = self._scan()
        self.assertEqual(records.type_id, self.env.ref("edi_rithum.rithum_in"))
        self.assertEqual(records.edi_exchange_state, "input_pending")

    def test_scanning_again_adds_nothing(self):
        self._scan()
        self.assertEqual(len(self._scan()), 1)


class TestRithumInbox(TransactionCase):
    """The shipped settings of Rithum (In) against a folder of real-looking names."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env.ref("edi_rithum.rithum_backend")
        storage = cls.env["fs.storage"].create(
            {"name": "Rithum inbox", "protocol": "odoofs", "code": "rithuminbox"}
        )
        cls.backend.write({"storage_id": storage.id, "input_dir_pending": "in"})

    def _scan(self, *names):
        fake_fs = mock.Mock()
        fake_fs.exists.return_value = True
        fake_fs.ls.return_value = [f"in/{name}" for name in names]
        storage_class = type(self.backend.storage_id)
        with mock.patch.object(
            storage_class, "fs", new_callable=mock.PropertyMock, return_value=fake_fs
        ):
            self.backend._storage_check_pending_input()
        return self.env["edi.exchange.record"].search(
            [("type_id", "=", self.env.ref("edi_rithum.rithum_in").id)]
        )

    def test_every_intchg_file_is_picked_up(self):
        names = (FILE_NAME, "3032327959.md57E9DE6E67A065E441E3C33661DB12779.intchg")
        records = self._scan(*names)
        self.assertEqual(sorted(records.mapped("exchange_filename")), sorted(names))

    def test_other_files_are_left_alone(self):
        records = self._scan(f"{FILE_NAME}.part", "readme.txt", "orders.INTCHG")
        self.assertFalse(records)
