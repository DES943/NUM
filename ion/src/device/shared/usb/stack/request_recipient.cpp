#include "request_recipient.h"

namespace Ion {
namespace Device {
namespace USB {

bool RequestRecipient::processSetupRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  if (request->followingTransaction() == SetupPacket::TransactionType::InTransaction) {
  // There is no data stage in this transaction, or the data stage will be in IN direction.
    if (!processSetupInRequest(request, transferBuffer, transferBufferLength, transferBufferMaxLength)) {
      m_ep0->stallTransaction();
      return false;
    }
    if (*transferBufferLength > 0 || request->wLength() > 0) {
      /* NUM : une requête IN qui annonce des données (wLength > 0) a une
       * phase de données, même si la réponse est vide : on envoie un paquet
       * vide, puis on attend le statut OUT de l'hôte. Avant, elle était
       * traitée comme une requête sans données : le statut de l'hôte restait
       * refusé (NAK) et la requête expirait côté hôte (500 ms par LIRE vide
       * de NUM Link). */
      m_ep0->computeZeroLengthPacketNeeded();
      m_ep0->sendSomeData();
    } else {
      m_ep0->sendSomeData();
      // On seeing a zero length packet, sendSomeData changed endpoint0 state to
      // LastDataIn, but it should be StatusIn as there was no data stage.
      m_ep0->setState(Endpoint0::State::StatusIn);
    }
  } else {
    // The following transaction will be an OUT transaction.
    m_ep0->clearForOutTransactions(request->wLength());
  }
  return true;
}

}
}
}
