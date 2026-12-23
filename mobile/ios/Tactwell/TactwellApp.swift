import AppIntents
import SwiftUI

/// Where the app should go next: set by a pairing link, by Siri, or by the Action button.
@MainActor
final class Route: ObservableObject {
    static let shared = Route()
    @Published var pairing = Pairing.saved
    @Published var asked: Pairing?          // a link was opened; nothing is saved until the user says yes
    @Published var opening = ""
    @Published var problem = ""

    func open(_ link: URL) {
        asked = Pairing(link: link)
        problem = asked == nil ? "That isn't a connect link from your PC. It starts with https and has a key in it." : ""
    }
}

@main
struct TactwellApp: App {
    @StateObject private var route = Route.shared

    var body: some Scene {
        WindowGroup {
            Group {
                if let pairing = route.pairing {
                    PCView(pairing: pairing, opening: $route.opening, problem: $route.problem)
                        .ignoresSafeArea()              // the page keeps clear of the notch itself
                        .overlay { if !route.problem.isEmpty { Welcome(route: route, connected: true) } }
                } else {
                    Welcome(route: route, connected: false)
                }
            }
            .background(Color(red: 0.063, green: 0.114, blue: 0.106))
            .preferredColorScheme(.dark)
            .onOpenURL { route.open($0) }
            .alert("Connect this iPhone?", isPresented: Binding(get: { route.asked != nil }, set: { if !$0 { route.asked = nil } }), presenting: route.asked) { p in
                Button("Connect") {
                    p.save()
                    route.problem = ""
                    route.pairing = p
                }
                Button("Not now", role: .cancel) {}
            } message: { p in
                Text("To \(p.url.host ?? ""). Say yes only if this is your own PC and you just asked it to connect a phone.")
            }
        }
    }
}

struct Welcome: View {
    @ObservedObject var route: Route
    let connected: Bool
    @State private var link = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(connected ? "Your PC can't be reached" : "Connect to your PC").font(.title.bold()).accessibilityAddTraits(.isHeader)
            if !route.problem.isEmpty { Text(route.problem) }
            if connected {
                Button("Try again") { route.problem = "" }.buttonStyle(.borderedProminent)
            } else {
                Text("1. Turn on Tailscale on this iPhone, with the same account as your PC.\n2. On the PC, open Settings and press Connect a phone.\n3. Copy the link it shows, and paste it here.")
                    .foregroundStyle(.secondary)
                TextField("https://your-pc/?token=", text: $link)
                    .textFieldStyle(.roundedBorder).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                Button("Next") {
                    if let u = URL(string: link.trimmingCharacters(in: .whitespacesAndNewlines)) { route.open(u) }
                }.buttonStyle(.borderedProminent).disabled(link.isEmpty)
            }
        }
        .padding(28)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .background(Color(red: 0.063, green: 0.114, blue: 0.106))
    }
}

/// "Talk to Tactwell", said to Siri or put on the Action button: Apple lets no ordinary app listen for its own name
/// all day, so the iPhone's own ear opens the door.
struct TalkIntent: AppIntent {
    static var title: LocalizedStringResource = "Talk"
    static var description = IntentDescription("Opens your assistant, ready to listen.")
    static var openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        Route.shared.opening = "talk"
        return .result()
    }
}

struct Shortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: TalkIntent(), phrases: ["Talk to \(.applicationName)", "Ask \(.applicationName)"],
                    shortTitle: "Talk", systemImageName: "mic.fill")
    }
}
