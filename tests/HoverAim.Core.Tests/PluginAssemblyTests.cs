using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

namespace HoverAim.Core.Tests;

/// <summary>
/// The OTD plugin ships as one file, HoverAim.dll, holding the filter, the Logger and HoverAim.Core's code. The type
/// names stay HoverAim.Plugin.HoverAimFilter / HoverAimLogger, because players' OTD settings name them.
/// Reads the plugin build next to this one (dotnet build -c Release at the repo root builds both).
/// </summary>
public class PluginAssemblyTests
{
    private static string PluginDll()
    {
        // .../tests/HoverAim.Core.Tests/bin/<Config>/net8.0/
        var here = new DirectoryInfo(AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar));
        var tfm = here.Name;
        var config = here.Parent!.Name;
        var root = here.Parent!.Parent!.Parent!.Parent!.Parent!.FullName;
        return Path.Combine(root, "src", "HoverAim.Plugin", "bin", config, tfm, "HoverAim.dll");
    }

    private static MetadataReader Open(out PEReader pe)
    {
        var path = PluginDll();
        Assert.True(File.Exists(path), $"no plugin build at {path} (run dotnet build at the repo root)");
        pe = new PEReader(File.OpenRead(path));
        return pe.GetMetadataReader();
    }

    private static HashSet<string> TypeNames(MetadataReader md) =>
        md.TypeDefinitions.Select(h => md.GetTypeDefinition(h))
            .Select(t => $"{md.GetString(t.Namespace)}.{md.GetString(t.Name)}").ToHashSet();

    [Fact]
    public void PluginIsOneAssemblyNamedHoverAim()
    {
        var md = Open(out var pe);
        using (pe)
        {
            Assert.Equal("HoverAim", md.GetString(md.GetAssemblyDefinition().Name));
        }
    }

    [Fact]
    public void PluginHoldsTheFilterTheLoggerAndTheCoreCode()
    {
        var md = Open(out var pe);
        using (pe)
        {
            var names = TypeNames(md);
            Assert.Contains("HoverAim.Plugin.HoverAimFilter", names);
            Assert.Contains("HoverAim.Plugin.HoverAimLogger", names);
            Assert.Contains("HoverAim.Core.Filter.AimFilter", names);
            Assert.Contains("HoverAim.Core.Log.LogWriter", names);
        }
    }

    [Fact]
    public void PluginReferencesNoHoverAimCoreAssembly()
    {
        var md = Open(out var pe);
        using (pe)
        {
            var refs = md.AssemblyReferences.Select(h => md.GetString(md.GetAssemblyReference(h).Name)).ToList();
            Assert.DoesNotContain("HoverAim.Core", refs);
            Assert.DoesNotContain(refs, r => r.StartsWith("HoverAim", StringComparison.Ordinal));
        }
    }

    [Fact]
    public void FilterReImplementsIDisposableSoOtdDisposeReachesIt()
    {
        // Base Dispose() isn't virtual: the filter re-declares IDisposable and its own Dispose, which clears the live
        // settings. An IDisposable.Dispose() call (what OTD makes) then lands on HoverAimFilter.Dispose.
        var md = Open(out var pe);
        using (pe)
        {
            var filter = md.TypeDefinitions.Select(h => md.GetTypeDefinition(h))
                .Single(t => md.GetString(t.Name) == "HoverAimFilter");
            var implementsIDisposable = filter.GetInterfaceImplementations()
                .Select(h => md.GetInterfaceImplementation(h).Interface)
                .Any(i => i.Kind == HandleKind.TypeReference &&
                          md.GetString(md.GetTypeReference((TypeReferenceHandle)i).Name) == "IDisposable");
            Assert.True(implementsIDisposable, "HoverAimFilter must list IDisposable itself");
            var dispose = filter.GetMethods().Select(h => md.GetMethodDefinition(h))
                .Single(m => md.GetString(m.Name) == "Dispose");
            Assert.True(dispose.Attributes.HasFlag(System.Reflection.MethodAttributes.Virtual), "Dispose must implement the interface");
            Assert.True(dispose.Attributes.HasFlag(System.Reflection.MethodAttributes.NewSlot));
        }
    }
}
