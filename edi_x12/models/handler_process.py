import logging

from psycopg2 import IntegrityError, OperationalError

from odoo import models
from odoo.exceptions import UserError

from odoo.addons.edi_core_oca.models.edi_exchange_record import EDIExchangeRecord

_logger = logging.getLogger(__name__)


class X12HandlerProcess(models.AbstractModel):
    _name = "edi.x12.handler.process"
    _inherit = "edi.oca.handler.process"
    _description = "EDI X12 Handler Process"

    def process(self, exchange_record: EDIExchangeRecord) -> None:
        """Hand the record to the mapping model named in the type's x12 settings.

        The framework turns only some exceptions into an error on the record
        (``edi.backend._swallable_exceptions``); any other one escapes and fails
        the job, rolling back every record it handled. An unexpected error of a
        mapping is the record's error, so it is raised as a ``UserError`` with
        the original message, and the traceback is logged. Database errors leave
        the transaction unusable: they go up untouched.
        """
        expected = exchange_record.backend_id._swallable_exceptions()
        try:
            exchange_record.type_id.x12_mapping().process(exchange_record)
        except (OperationalError, IntegrityError):
            raise
        except expected:
            raise
        except Exception as error:
            _logger.exception(
                "Exchange record %s could not be processed", exchange_record.id
            )
            raise UserError(
                self.env._(
                    "Unexpected error while processing the file: %(error)s",
                    error=str(error) or type(error).__name__,
                )
            ) from error
