#include "file_service.h"
#include <string.h>

namespace Link {

constexpr char FileService::k_temporaryName[];

using Ion::Storage;
using Record = Ion::Storage::Record;

static uint32_t getU32(const uint8_t * data) {
  return data[0] | (data[1] << 8) | (data[2] << 16) | (static_cast<uint32_t>(data[3]) << 24);
}

static void putU32(uint8_t * data, uint32_t value) {
  for (int i = 0; i < 4; i++) {
    data[i] = static_cast<uint8_t>(value >> (8 * i));
  }
}

/* Nom précédé de sa longueur (u8), à partir de offset. false s'il dépasse le
 * message, s'il est vide ou trop long. */
static bool readName(const uint8_t * data, size_t length, size_t offset, char * name) {
  if (offset >= length) {
    return false;
  }
  size_t nameLength = data[offset];
  if (nameLength == 0 || nameLength > FileService::k_maxNameLength || offset + 1 + nameLength > length) {
    return false;
  }
  memcpy(name, data + offset + 1, nameLength);
  name[nameLength] = 0;
  return strlen(name) == nameLength;  // pas de '\0' au milieu
}

// Dernier point du nom, nullptr s'il n'y en a pas (liba n'a pas strrchr)
static const char * lastDot(const char * name) {
  const char * dot = nullptr;
  for (const char * c = name; *c != 0; c++) {
    if (*c == '.') {
      dot = c;
    }
  }
  return dot;
}

static bool hasExtension(const char * name, const char * extension) {
  const char * dot = lastDot(name);
  return dot != nullptr && strcmp(dot + 1, extension) == 0;
}

static size_t recordSize(size_t nameLength, size_t valueSize) {
  return sizeof(Storage::record_size_t) + nameLength + 1 + valueSize;
}

/* Contenu d'un fichier tel qu'il circule : le texte pour un script (sans
 * l'octet d'état ni le '\0'), l'enregistrement brut sinon. */
static const uint8_t * fileContent(Record record, uint32_t * size) {
  Record::Data value = record.value();
  const uint8_t * data = static_cast<const uint8_t *>(value.buffer);
  if (hasExtension(record.fullName(), "py") && value.size >= 1) {
    size_t length = 0;
    while (length < value.size - 1 && data[1 + length] != 0) {
      length++;
    }
    *size = length;
    return data + 1;
  }
  *size = value.size;
  return data;
}

static void destroy(Record record) {
  if (record.isNull()) {
    return;
  }
  Storage * storage = Storage::sharedStorage();
  storage->destroyRecord(record);
  storage->emptyTrash();      // libérer la place tout de suite
  storage->notifyChangeToDelegate();
}

static constexpr uint8_t k_bom[] = {0xEF, 0xBB, 0xBF};

size_t LineEndings::feed(const uint8_t * in, size_t count, uint8_t * out) {
  size_t written = 0;
  for (size_t i = 0; i < count; i++) {
    uint8_t c = in[i];
    if (!m_bomDone) {
      if (c == k_bom[m_bomMatched]) {
        if (++m_bomMatched == sizeof(k_bom)) {
          m_bomDone = true;   // BOM complet : jeté
        }
        continue;
      }
      // Pas un BOM : on rend ce qui avait été retenu
      memcpy(out + written, k_bom, m_bomMatched);
      written += m_bomMatched;
      m_bomDone = true;
    }
    if (c == '\r') {
      out[written++] = '\n';
      m_afterCR = true;
      continue;
    }
    if (c == '\n' && m_afterCR) {
      m_afterCR = false;      // le LF d'un CRLF : déjà écrit
      continue;
    }
    m_afterCR = false;
    out[written++] = c;
  }
  return written;
}

size_t LineEndings::finish(uint8_t * out) {
  size_t written = 0;
  if (!m_bomDone) {
    memcpy(out, k_bom, m_bomMatched);
    written = m_bomMatched;
    m_bomDone = true;
  }
  return written;
}

FileService::FileService(Session * session) :
  m_session(session),
  m_rxActive(false),
  m_rxInPlace(false),
  m_txState(TxState::Idle),
  m_lastTxId(0),
  m_activity{},
  m_listing(false)
{
  // Reste d'un transfert interrompu par un redémarrage
  destroy(Storage::sharedStorage()->recordNamed(k_temporaryName));
}

bool FileService::ScriptNameCompliant(const char * name) {
  const char * dot = lastDot(name);
  if (dot == nullptr || dot == name || strcmp(dot, ".py") != 0) {
    return false;
  }
  if (!((name[0] >= 'a' && name[0] <= 'z') || name[0] == '_')) {
    return false;
  }
  for (const char * c = name; c < dot; c++) {
    if (!((*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9') || *c == '_')) {
      return false;
    }
  }
  return true;
}

/* ---------- Envoi ---------- */

bool FileService::send(const uint8_t * data, size_t length, uint8_t flags) {
  return m_session->sendReliable(k_portFiles, flags, data, length);
}

bool FileService::reply(uint8_t command, uint8_t id, uint8_t code) {
  uint8_t message[3] = {command, id, code};
  return send(message, command == k_accept ? 2 : 3);
}

/* ---------- Réception ---------- */

bool FileService::reliableReceived(uint8_t port, uint8_t flags, const uint8_t * data, size_t length) {
  if (port != k_portFiles || length < 1) {
    return true;              // pas pour nous : jeté
  }
  if (flags != k_flagFirstLast) {
    /* Messages en plusieurs trames : la calculatrice n'en reçoit pas (aucune
     * commande vers elle ne dépasse le MTU). Jeté. */
    return true;
  }
  switch (data[0]) {
    case k_offer:
      return handleOffer(data, length);
    case k_block:
      return handleBlock(data, length);
    case k_end:
      return handleEnd(data, length);
    case k_accept:
      if (length >= 2 && m_txState == TxState::Offered && data[1] == m_txId) {
        m_txState = TxState::Sending;
        m_txPosition = 0;
      }
      return true;
    case k_refuse:
      if (length >= 2 && m_txState == TxState::Offered && data[1] == m_txId) {
        m_txState = TxState::Idle;
      }
      return true;
    case k_result:
      if (length >= 2 && m_txState != TxState::Idle && data[1] == m_txId) {
        m_txState = TxState::Idle;
        note(length >= 3 && data[2] == k_resultOk ? Action::Sent : Action::Failed, m_txName);
      }
      return true;
    case k_cancel:
      if (length >= 2) {
        handleCancel(data[1]);
      }
      return true;
    case k_listQuery:
    {
      size_t filterLength = length - 1;
      if (filterLength >= sizeof(m_listFilter)) {
        filterLength = sizeof(m_listFilter) - 1;
      }
      memcpy(m_listFilter, data + 1, filterLength);
      m_listFilter[filterLength] = 0;
      m_listing = true;       // la LISTE part dans reliablePump
      m_listFirst = true;
      m_listIndex = 0;
      return true;
    }
    case k_request:
      return handleRequest(data, length);
    case k_delete:
      return handleDelete(data, length);
    default:
      return true;
  }
}

bool FileService::handleOffer(const uint8_t * data, size_t length) {
  if (length < 11) {
    return true;
  }
  if (m_session->reliableFreeSlots() < 1) {
    return false;             // pas de place pour répondre : on la reprendra
  }
  uint8_t id = data[1];
  uint32_t size = getU32(data + 2);
  uint32_t crc = getU32(data + 6);
  if (m_rxActive) {
    abortReceive();           // un seul transfert à la fois : le nouveau gagne
  }
  char name[k_maxNameLength + 1];
  if (!readName(data, length, 10, name) || !ScriptNameCompliant(name)
      || (m_writeFilter != nullptr && !m_writeFilter(name))) {
    reply(k_refuse, id, k_refuseRefused);
    return true;
  }
  Storage * storage = Storage::sharedStorage();
  destroy(storage->recordNamed(k_temporaryName));

  /* Place nécessaire : l'enregistrement temporaire puis son renommage (le nom
   * le plus long compte). S'il n'y a pas la place mais qu'elle se libère en
   * supprimant l'ancien fichier du même nom, on écrit directement à sa place
   * (l'ancien est alors perdu si le transfert échoue). */
  size_t valueSize = static_cast<size_t>(size) + 2;   // état + texte + '\0'
  size_t nameLength = strlen(name);
  size_t longest = nameLength > strlen(k_temporaryName) ? nameLength : strlen(k_temporaryName);
  if (size > 0xFFFF || recordSize(longest, valueSize) >= 0xFFFF) {
    reply(k_refuse, id, k_refuseNoSpace);
    return true;
  }
  Record existing = storage->recordNamed(name);
  uint8_t status = k_defaultScriptStatus;
  size_t existingSize = 0;
  if (!existing.isNull()) {
    Record::Data value = existing.value();
    existingSize = recordSize(nameLength, value.size);
    if (value.size >= 1) {
      status = *static_cast<const uint8_t *>(value.buffer) & 0x01;  // garde l'import auto
    }
  }
  size_t available = storage->availableSize();
  bool inPlace = false;
  if (recordSize(longest, valueSize) > available) {
    if (existing.isNull() || recordSize(nameLength, valueSize) > available + existingSize) {
      reply(k_refuse, id, k_refuseNoSpace);
      return true;
    }
    inPlace = true;
    destroy(existing);
  }
  const char * recordName = inPlace ? name : k_temporaryName;
  if (storage->createRecordWithFullName(recordName, &status, 1) != Record::ErrorStatus::None) {
    reply(k_refuse, id, k_refuseNoSpace);
    return true;
  }
  /* Taille finale sans tampon : on donne à l'enregistrement toute la place
   * libre, puis on rend ce qui dépasse. */
  Record record = storage->recordNamed(recordName);
  storage->putAvailableSpaceAtEndOfRecord(record);
  storage->getAvailableSpaceFromEndOfRecord(record, record.value().size - valueSize);

  m_rxActive = true;
  m_rxInPlace = inPlace;
  m_rxId = id;
  m_rxStatus = status;
  m_rxSize = size;
  m_rxCrc = crc;
  m_rxReceived = 0;
  m_rxRunningCrc = 0;
  m_rxWritten = 0;
  m_rxLineEndings.reset();
  strlcpy(m_rxName, name, sizeof(m_rxName));
  reply(k_accept, id, 0);
  return true;
}

bool FileService::handleBlock(const uint8_t * data, size_t length) {
  if (length < k_blockHeader || !m_rxActive || data[1] != m_rxId) {
    return true;              // transfert inconnu ou déjà fini : ignoré
  }
  uint32_t position = getU32(data + 2);
  size_t count = length - k_blockHeader;
  Record record = Storage::sharedStorage()->recordNamed(receivingRecordName());
  bool valid = position == m_rxReceived && count <= m_rxSize - position
    && !record.isNull() && record.value().size == m_rxSize + 2;
  if (!valid) {
    if (m_session->reliableFreeSlots() < 1) {
      return false;
    }
    uint8_t id = m_rxId;
    abortReceive();
    reply(k_result, id, k_resultWriteFailed);
    return true;
  }
  /* Écriture directe dans l'enregistrement, après l'octet d'état, fins de
   * ligne converties. Le CRC porte sur les octets reçus. */
  uint8_t * buffer = const_cast<uint8_t *>(static_cast<const uint8_t *>(record.value().buffer));
  m_rxWritten += m_rxLineEndings.feed(data + k_blockHeader, count, buffer + 1 + m_rxWritten);
  m_rxReceived += count;
  m_rxRunningCrc = Crc32(data + k_blockHeader, count, m_rxRunningCrc);
  return true;
}

bool FileService::handleEnd(const uint8_t * data, size_t length) {
  if (length < 2 || !m_rxActive || data[1] != m_rxId) {
    return true;
  }
  if (m_session->reliableFreeSlots() < 1) {
    return false;
  }
  uint8_t id = m_rxId;
  Storage * storage = Storage::sharedStorage();
  Record record = storage->recordNamed(receivingRecordName());
  uint8_t result = k_resultOk;
  if (record.isNull() || m_rxReceived != m_rxSize) {
    result = k_resultWriteFailed;
  } else if (m_rxRunningCrc != m_rxCrc) {
    result = k_resultBadCrc;
  } else {
    uint8_t * buffer = const_cast<uint8_t *>(static_cast<const uint8_t *>(record.value().buffer));
    m_rxWritten += m_rxLineEndings.finish(buffer + 1 + m_rxWritten);
    // Le texte converti peut être plus court : on rend la place en trop
    if (m_rxWritten < m_rxSize) {
      storage->getAvailableSpaceFromEndOfRecord(record, m_rxSize - m_rxWritten);
      buffer = const_cast<uint8_t *>(static_cast<const uint8_t *>(record.value().buffer));
    }
    buffer[0] = m_rxStatus;
    buffer[1 + m_rxWritten] = 0;
    if (!m_rxInPlace) {
      destroy(storage->recordNamed(m_rxName));   // l'ancienne version
      if (record.setName(m_rxName) != Record::ErrorStatus::None) {
        result = k_resultWriteFailed;
      }
    }
  }
  if (result == k_resultOk) {
    m_rxActive = false;
    storage->notifyChangeToDelegate(storage->recordNamed(m_rxName));
    note(Action::Received, m_rxName);
  } else {
    note(Action::Failed, m_rxName);
    abortReceive();
  }
  reply(k_result, id, result);
  return true;
}

void FileService::abortReceive() {
  if (m_rxActive) {
    destroy(Storage::sharedStorage()->recordNamed(receivingRecordName()));
  }
  m_rxActive = false;
}

void FileService::handleCancel(uint8_t id) {
  if (m_rxActive && id == m_rxId) {
    abortReceive();
  }
  if (m_txState != TxState::Idle && id == m_txId) {
    m_txState = TxState::Idle;
  }
}

bool FileService::handleRequest(const uint8_t * data, size_t length) {
  if (m_session->reliableFreeSlots() < 1) {
    return false;
  }
  char name[k_maxNameLength + 1];
  Record record;
  if (readName(data, length, 1, name) && strcmp(name, k_temporaryName) != 0) {
    record = Storage::sharedStorage()->recordNamed(name);
  }
  if (m_txState != TxState::Idle || record.isNull()) {
    // Occupé ou fichier inconnu : REFUSE avec l'id 0 (aucune OFFRE)
    reply(k_refuse, 0, k_refuseRefused);
    return true;
  }
  uint32_t size;
  const uint8_t * content = fileContent(record, &size);
  m_lastTxId = m_lastTxId == 0xFF ? 1 : m_lastTxId + 1;   // jamais 0
  m_txId = m_lastTxId;
  m_txSize = size;
  m_txPosition = 0;
  strlcpy(m_txName, name, sizeof(m_txName));
  uint8_t offer[11 + k_maxNameLength];
  size_t nameLength = strlen(name);
  offer[0] = k_offer;
  offer[1] = m_txId;
  putU32(offer + 2, size);
  putU32(offer + 6, Crc32(content, size));
  offer[10] = static_cast<uint8_t>(nameLength);
  memcpy(offer + 11, name, nameLength);
  send(offer, 11 + nameLength);
  m_txState = TxState::Offered;
  return true;
}

bool FileService::handleDelete(const uint8_t * data, size_t length) {
  if (m_session->reliableFreeSlots() < 1) {
    return false;
  }
  char name[k_maxNameLength + 1];
  Record record;
  if (readName(data, length, 1, name) && strcmp(name, k_temporaryName) != 0
      && !(m_rxActive && m_rxInPlace && strcmp(name, m_rxName) == 0)
      && (m_writeFilter == nullptr || m_writeFilter(name))) {
    record = Storage::sharedStorage()->recordNamed(name);
  }
  bool found = !record.isNull();
  destroy(record);
  if (found) {
    note(Action::Deleted, name);
  }
  reply(k_result, 0, found ? k_resultOk : k_resultWriteFailed);
  return true;
}

/* ---------- Émission au fil de l'eau ---------- */

void FileService::reliablePump() {
  /* Une place reste toujours libre dans la fenêtre pour les réponses
   * (ACCEPTE, RÉSULTAT...) : les envois longs s'arrêtent à 2. */
  while (m_listing && m_session->reliableFreeSlots() >= 2) {
    sendListFrame();
  }
  while (m_txState == TxState::Sending && m_session->reliableFreeSlots() >= 2) {
    sendNextBlock();
  }
}

void FileService::sendNextBlock() {
  Record record = Storage::sharedStorage()->recordNamed(m_txName);
  uint32_t size = 0;
  const uint8_t * content = record.isNull() ? nullptr : fileContent(record, &size);
  if (content == nullptr || size != m_txSize) {
    // Fichier supprimé ou modifié pendant l'envoi
    uint8_t cancel[2] = {k_cancel, m_txId};
    send(cancel, sizeof(cancel));
    m_txState = TxState::Idle;
    return;
  }
  if (m_txPosition >= m_txSize) {
    uint8_t end[2] = {k_end, m_txId};
    send(end, sizeof(end));
    m_txState = TxState::Finished;
    return;
  }
  uint8_t block[k_mtu];
  size_t count = m_session->mtu() - k_blockHeader;
  if (count > m_txSize - m_txPosition) {
    count = m_txSize - m_txPosition;
  }
  block[0] = k_block;
  block[1] = m_txId;
  putU32(block + 2, m_txPosition);
  memcpy(block + k_blockHeader, content + m_txPosition, count);
  if (send(block, k_blockHeader + count)) {
    m_txPosition += count;
  }
}

void FileService::sendListFrame() {
  Storage * storage = Storage::sharedStorage();
  uint8_t frame[k_mtu];
  size_t mtu = m_session->mtu();
  size_t length = 0;
  uint8_t flags = 0;
  if (m_listFirst) {
    frame[length++] = k_list;
    flags |= k_flagFirst;
  }
  size_t emptyLength = length;
  int count = storage->numberOfRecords();
  while (m_listIndex < count) {
    Record record = storage->recordAtIndex(m_listIndex);
    const char * name = record.fullName();
    if (name == nullptr || strcmp(name, k_temporaryName) == 0
        || (m_listFilter[0] != 0 && !hasExtension(name, m_listFilter))) {
      m_listIndex++;
      continue;
    }
    size_t nameLength = strlen(name);
    if (nameLength > 255) {
      nameLength = 255;
    }
    if (length + 5 + nameLength > mtu) {
      if (length == emptyLength) {
        m_listIndex++;        // ne tiendra jamais : sauté
        continue;
      }
      break;                  // trame suivante
    }
    uint32_t size;
    fileContent(record, &size);
    putU32(frame + length, size);
    frame[length + 4] = static_cast<uint8_t>(nameLength);
    memcpy(frame + length + 5, name, nameLength);
    length += 5 + nameLength;
    m_listIndex++;
  }
  if (m_listIndex >= count) {
    flags |= k_flagLast;
  }
  if (send(frame, length, flags)) {
    m_listFirst = false;
    if (flags & k_flagLast) {
      m_listing = false;
    }
  } else {
    m_listing = false;        // ne devrait pas arriver (place vérifiée)
  }
}

/* ---------- Session ---------- */

void FileService::reliableReset() {
  abortReceive();
  m_txState = TxState::Idle;
  m_listing = false;
}

void FileService::note(Action action, const char * name) {
  switch (action) {
    case Action::Received: m_activity.received++; break;
    case Action::Sent: m_activity.sent++; break;
    case Action::Deleted: m_activity.deleted++; break;
    case Action::Failed: m_activity.failed++; break;
    default: break;
  }
  m_activity.last = action;
  strlcpy(m_activity.lastName, name, sizeof(m_activity.lastName));
}

}
