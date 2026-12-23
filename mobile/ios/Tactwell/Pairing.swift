import Foundation
import Security

/// The PC this iPhone belongs to. The address is not a secret; the key is kept in the Keychain, on this phone only.
struct Pairing: Equatable {
    let url: URL
    let key: String

    /// Reads "tactwell://pair?url=…&token=…" or the PC's own "https://…/?token=…". HTTPS only, so the key never travels
    /// in the clear, and only the address itself is taken from the link.
    init?(link: URL) {
        guard let parts = URLComponents(url: link, resolvingAgainstBaseURL: false) else { return nil }
        let items = parts.queryItems ?? []
        guard let key = items.first(where: { $0.name == "token" })?.value, !key.isEmpty, key.count <= 200 else { return nil }
        let address = parts.scheme == "tactwell" && parts.host == "pair"
            ? items.first(where: { $0.name == "url" })?.value ?? "" : link.absoluteString
        guard let to = URLComponents(string: address), to.scheme == "https", let host = to.host, !host.isEmpty, to.user == nil else { return nil }
        var clean = URLComponents()
        clean.scheme = "https"
        clean.host = host
        clean.port = to.port
        guard let url = clean.url else { return nil }
        self.url = url
        self.key = key
    }

    private init(url: URL, key: String) {
        self.url = url
        self.key = key
    }

    func holds(_ other: URL?) -> Bool {
        other?.scheme == "https" && other?.host == url.host && (other?.port ?? 443) == (url.port ?? 443)
    }

    // MARK: kept on the phone

    private static let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "app.tactwell.key"]

    static var saved: Pairing? {
        guard let text = UserDefaults.standard.string(forKey: "url"), let url = URL(string: text) else { return nil }
        var found: CFTypeRef?
        let ask = item.merging([kSecReturnData as String: true]) { $1 }
        guard SecItemCopyMatching(ask as CFDictionary, &found) == errSecSuccess, let data = found as? Data,
              let key = String(data: data, encoding: .utf8) else { return nil }
        return Pairing(url: url, key: key)
    }

    func save() {
        SecItemDelete(Self.item as CFDictionary)
        SecItemAdd(Self.item.merging([kSecValueData as String: Data(key.utf8),
                                      kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]) { $1 } as CFDictionary, nil)
        UserDefaults.standard.set(url.absoluteString, forKey: "url")
        UserDefaults.standard.set(false, forKey: "handed")
    }
}
