# frozen_string_literal: true

# Run inside "brew ruby" on the target platform. The planner and each disposable
# build use the same graph. A poured bottle needs its runtime dependencies only.
require "digest"
require "json"

Formulary.enable_factory_cache!
pending = ENV.fetch("HOMEBREW_FORMULAE").split
graph = {}
until pending.empty?
  name = pending.pop
  next if graph.key?(name)

  begin
    formula = Formula[name]
    bottled = formula.bottled?
    incompatible = formula.requirements.any? do |req|
      %w[ArchRequirement LinuxRequirement MacOSRequirement].include?(req.class.name) &&
        !req.satisfied?
    end
    unsupported = if formula.disabled?
      "disabled"
    elsif incompatible
      "platform"
    end

    children = []
    unless unsupported
      formula.deps.each do |dep|
        next unless dep.required? || dep.recommended? || (!bottled && dep.build?)
        next if dep.uses_from_macos? && dep.use_macos_install?
        # build_root.sh supplies this build tool from Xcode on Sequoia.
        next if name == "swift-protobuf" && dep.name == "swift" && dep.build?

        children << dep.to_formula.name
      end
    end
    graph[name] = {
      version: formula.pkg_version.to_s,
      recipe: Digest::SHA256.file(formula.path).hexdigest,
      bottled: bottled,
      unsupported: unsupported,
      deps: children.uniq,
    }
    pending.concat(children)
  rescue FormulaUnavailableError => e
    warn "#{name}: #{e.message}"
    graph[name] = { version: "", recipe: "", bottled: false, unsupported: "unresolved", deps: [] }
  end
end
puts JSON.generate(graph)
