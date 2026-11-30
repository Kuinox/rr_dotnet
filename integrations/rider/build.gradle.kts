plugins {
    java
    id("org.jetbrains.intellij.platform") version "2.9.0"
}

group = "io.github.kuinox"
version = "0.1.0"
repositories {
    mavenCentral()
    intellijPlatform { defaultRepositories() }
}
dependencies {
    intellijPlatform {
        rider("2025.2.4", useInstaller = false)
        plugin("com.redhat.devtools.lsp4ij:0.30.1")
    }
    testImplementation("junit:junit:4.13.2")
}
java { toolchain.languageVersion.set(JavaLanguageVersion.of(21)) }
intellijPlatform {
    pluginConfiguration { ideaVersion { sinceBuild.set("252"); untilBuild.set("252.*") } }
}
