from odoo import models


class EdiBackend(models.Model):
    _inherit = "edi.backend"

    def _storage_exchange_type_pending_input_domain(self) -> list:
        """Extends edi.backend._storage_exchange_type_pending_input_domain.

        The storage scan makes a record of every input type for each file it finds.
        An input type of an X12 backend without a receive handler is made by
        processing another record (the orders split from a Rithum file), never
        downloaded: a record of it made by the scan would sit pending forever,
        since only types with a receive handler are received.
        """
        domain = super()._storage_exchange_type_pending_input_domain()
        if self.backend_type_id != self.env.ref("edi_x12.edi_backend_x12"):
            return domain
        return [*domain, ("receive_model_id", "!=", False)]
