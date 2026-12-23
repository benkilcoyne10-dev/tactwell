# What only the owner can do

## Google Play

1. **Open a developer account** at play.google.com/console, confirm who you are, and pay the one-time fee it shows. It has long been
   25 US dollars; the page we could check doesn't say, so read the amount before paying.
2. **Choose personal or organization.** A new personal account has to run a
   [closed test with at least 12 testers for 14 days in a row](https://support.google.com/googleplay/android-developer/answer/14151465)
   before the app can go public.
3. **Make the upload key** in Android Studio (Build, Generate Signed Bundle) and keep it off GitHub. Let Google hold the app signing key.
4. **Start the build** on GitHub, download `app-release.aab`, sign it with that key, and upload it to Closed testing.
5. **Fill in** the listing, data safety and foreground service forms from `LISTING.md`, link the privacy page, and send it.

Since August 31, 2026 new apps and updates must [target Android 16 (API 36)](https://support.google.com/googleplay/android-developer/answer/11926878); the GitHub build does.
From February 1, 2027 updates must [support 16 KB pages](https://developer.android.com/guide/practices/page-sizes); the bundle passes both checks named there.

## App Store

1. **Join the Apple Developer Program**: [99 US dollars a year](https://developer.apple.com/programs/), with your own
   Apple Account. Trying the app on your own iPhone through Xcode works with a free account; TestFlight and the store don't.
2. **A Mac with Xcode**, or GitHub's, and **a real iPhone** to try it on.
3. **Set the team** in Xcode; the project has none.
4. **Test on the iPhone**: pairing, the microphone, the voice after the phone slept, "Siri, talk to Tactwell", the Action button.
5. **TestFlight first**, then the store.

Apple's [review rules](https://developer.apple.com/app-store/review/guidelines/) that matter most here:

- **4.2**: an app has to be more than a website. The Siri phrase and the Action button help; a share sheet and
  notifications would help more. This is the most likely reason for a no.
- **4.2.7**: an app that shows another computer's software must connect to a computer the user owns, on the same private
  network. That is what this is.
- **2.5.4**: background audio only for playing or calls. That is why there is no listening for the name.
- **2.5.14**: recording needs a clear yes and a visible sign. iOS shows its own.
