"""What an upgrade of the module must leave as the user set it."""

from odoo.tests.common import TransactionCase
from odoo.tools import convert_file


class TestUpgrade(TransactionCase):
    def test_an_upgrade_keeps_the_inventory_schedule_switched_on(self):
        cron = self.env.ref("edi_rithum_costco.ir_cron_costco_inventory")
        cron.active = True
        # What an upgrade of the module does with the file.
        convert_file(
            self.env, "edi_rithum_costco", "data/ir_cron.xml", {}, mode="update"
        )
        self.assertTrue(cron.active)
