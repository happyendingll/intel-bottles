"""Narrow build-only fixes in the disposable Intel runner's tap."""

from pathlib import Path
import sys

# FFmpeg 8538c65284488a4d6fb16e1a2f1624269b98e7bc, Vulkan-Headers 1.4.370.
VULKAN = """    inreplace "libavutil/hwcontext_vulkan.c", "VK_KHR_PORTABILITY_SUBSET_EXTENSION_NAME", '"VK_KHR_portability_subset"'
"""

# OpenSearch df27dfdf0267c88e61b43417092127b4bff7c406 removed the archive
# projects. Derive both from their arm64 counterparts, including the empty
# project directories required by Gradle 9. Only the no-JDK target is built.
ARCHIVES = r"""    %w[darwin-tar no-jdk-darwin-tar].each do |name|
      mkdir_p "distribution/archives/#{name}"
      touch "distribution/archives/#{name}/build.gradle"
    end
    inreplace "settings.gradle", "  'distribution:archives:darwin-arm64-tar',",
              "  'distribution:archives:darwin-tar',\n  'distribution:archives:no-jdk-darwin-tar',\n  'distribution:archives:darwin-arm64-tar',"
    inreplace "distribution/build.gradle", "['archives:darwin-arm64-tar',",
              "['archives:darwin-tar',\n 'archives:darwin-arm64-tar',"
    archives = Pathname("distribution/archives/build.gradle")
    source = archives.read
    %w[darwinArm64Tar noJdkDarwinArm64Tar].each do |target|
      template = source[/^  #{target} \{\n.*?^  \}\n/m]
      raise "Unexpected OpenSearch archive template" unless template&.include?("darwin-arm64")
      intel = template.sub("Arm64Tar", "Tar").gsub("darwin-arm64", "darwin-x64").gsub("'arm64'", "'x64'")
      source.sub!(template, intel + "\n" + template)
    end
    File.write(archives, source)
"""

FIXES = {
    "ffmpeg-full": ('  sha256 "1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433"',
                    VULKAN),
    "opensearch": ('      revision: "8f41a7a09efd4fc25dfb52f8fa392a1bb930c260"', ARCHIVES),
    # Keep the two SBCL certification passes ordered while building ACL2 8.7.
    "acl2": ('  sha256 "d6013c22e190cbd702870d296b5370a068c14625bf7f9d305d2d87292b594d52"',
             "    ENV.deparallelize\n"),
}


def patch(name, source):
    pin, snippet = FIXES[name]
    if pin not in source.splitlines() or snippet in source:
        return source
    if source.count("  def install\n") != 1:
        raise ValueError(f"unexpected {name} install block")
    return source.replace("  def install\n", "  def install\n" + snippet)


if __name__ == "__main__":
    path = Path(sys.argv[1])
    original = path.read_text()
    updated = patch(path.stem, original)
    if updated != original:
        path.write_text(updated)
        print(f"Applied Intel build fix for {path.stem}")
