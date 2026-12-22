// Locks a secret with a key that only this Mac's Secure Enclave can use, and only after the
// person confirms with Touch ID or their Mac password. The secret passes through stdin and
// stdout, never through arguments, which other programs can read.
//
//   keyhelper available          exit code 0 if this Mac can do it
//   keyhelper seal               secret on stdin, JSON on stdout
//   keyhelper open "<reason>"    JSON on stdin, secret on stdout
//
// Exit codes: 1 failed, 2 the person cancelled, 3 the key does not work on this Mac.

import CryptoKit
import Foundation
import LocalAuthentication
import Security

struct Sealed: Codable {
    let key: Data        // The enclave's own encrypted form of the private key. Useless on another Mac.
    let ephemeral: Data
    let box: Data
}

func fail(_ code: Int32, _ text: String) -> Never {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    exit(code)
}

func wrappingKey(_ shared: SharedSecret, _ ephemeral: Data) -> SymmetricKey {
    shared.hkdfDerivedSymmetricKey(using: SHA256.self, salt: ephemeral,
                                   sharedInfo: Data("omnisort-vault-v1".utf8), outputByteCount: 32)
}

func seal(_ secret: Data) throws -> Data {
    var flags: SecAccessControlCreateFlags = [.privateKeyUsage, .userPresence]
    #if TESTING
    flags = [.privateKeyUsage]
    #endif
    guard let access = SecAccessControlCreateWithFlags(
        nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, flags, nil) else { fail(1, "No access control") }
    let key = try SecureEnclave.P256.KeyAgreement.PrivateKey(accessControl: access)
    let once = P256.KeyAgreement.PrivateKey()
    let ephemeral = once.publicKey.x963Representation
    let shared = try once.sharedSecretFromKeyAgreement(with: key.publicKey)
    let box = try AES.GCM.seal(secret, using: wrappingKey(shared, ephemeral)).combined!
    return try JSONEncoder().encode(Sealed(key: key.dataRepresentation, ephemeral: ephemeral, box: box))
}

func open(_ data: Data, reason: String) throws -> Data {
    let sealed = try JSONDecoder().decode(Sealed.self, from: data)
    let context = LAContext()
    context.localizedReason = reason
    let key: SecureEnclave.P256.KeyAgreement.PrivateKey
    do {
        key = try .init(dataRepresentation: sealed.key, authenticationContext: context)
    } catch { fail(3, "This key belongs to another Mac") }
    let shared = try key.sharedSecretFromKeyAgreement(with: .init(x963Representation: sealed.ephemeral))
    return try AES.GCM.open(.init(combined: sealed.box), using: wrappingKey(shared, sealed.ephemeral))
}

let arguments = CommandLine.arguments
guard SecureEnclave.isAvailable else { fail(3, "This Mac has no Secure Enclave") }
do {
    switch arguments.dropFirst().first {
    case "available":
        break
    case "seal":
        FileHandle.standardOutput.write(try seal(FileHandle.standardInput.readDataToEndOfFile()))
    case "open":
        FileHandle.standardOutput.write(try open(FileHandle.standardInput.readDataToEndOfFile(),
                                                 reason: arguments.count > 2 ? arguments[2] : "open your files"))
    default:
        fail(1, "Unknown command")
    }
} catch let error as LAError where [.userCancel, .systemCancel, .appCancel].contains(error.code) {
    fail(2, "Cancelled")
} catch {
    fail(1, error.localizedDescription)
}
