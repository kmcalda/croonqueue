# Release builds currently keep minification disabled. If enabled later, keep
# kotlinx.serialization models and NewPipeExtractor's Rhino player script support.
-keep class org.mozilla.javascript.** { *; }
-keep class org.mozilla.classfile.ClassFileWriter
-dontwarn org.mozilla.javascript.tools.**
