using System.Diagnostics;
using HoverAim.Core.Filter;
using Xunit.Abstractions;

namespace HoverAim.Core.Tests;

/// <summary>The Native AOT simulator (built by tool/scripts/publish-sim.sh, path in HOVERAIM_SIM_AOT) must write the
/// same bytes as the JIT build. Without the variable every test returns early (xunit 2.9 cannot skip at runtime).</summary>
public class SimAotGoldenTests(ITestOutputHelper output) : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory("simaot").FullName;

    public void Dispose() => Directory.Delete(_dir, true);

    private static string Aot => Environment.GetEnvironmentVariable("HOVERAIM_SIM_AOT") ?? "";

    private bool Skipped()
    {
        if (Aot.Length > 0) return false;
        output.WriteLine("HOVERAIM_SIM_AOT not set: skipped");
        return true;
    }

    private static Process Start(string args) => Process.Start(new ProcessStartInfo(Aot, args)
    {
        RedirectStandardInput = true,
        RedirectStandardOutput = true,
        UseShellExecute = false,
    })!;

    private static byte[] Golden(string name) => File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "Golden", name + ".bin"));

    [Theory]
    [MemberData(nameof(SimGoldenTests.Names), MemberType = typeof(SimGoldenTests))]
    public void ServeModeGivesTheGoldenBytes(string name)
    {
        if (Skipped()) return;
        var log = Path.Combine(_dir, "log.haim");
        SimGoldenData.WriteLog(log);
        var outPath = Path.Combine(_dir, name + ".bin");

        using var p = Start("--serve");
        p.StandardInput.WriteLine(SimGoldenData.ServeLine(name, log, outPath));
        p.StandardInput.Flush();
        var reply = p.StandardOutput.ReadLine();

        Assert.StartsWith("ok ", reply);
        Assert.Equal(Golden(name), File.ReadAllBytes(outPath));
        p.StandardInput.Close();
        Assert.True(p.WaitForExit(5000));
        Assert.Equal(0, p.ExitCode);
    }

    [Fact]
    public void DefaultsMatchTheJitBuild()
    {
        if (Skipped()) return;
        using var p = Start("--defaults");
        var stdout = p.StandardOutput.ReadToEnd();
        Assert.True(p.WaitForExit(5000));
        Assert.Equal(new FilterParams().ToJson() + Environment.NewLine, stdout);
    }

    [Fact]
    public void ABadRequestGetsAnErrorLine()
    {
        if (Skipped()) return;
        var log = Path.Combine(_dir, "log.haim");
        SimGoldenData.WriteLog(log);
        string J(string s) => System.Text.Json.JsonSerializer.Serialize(s);

        using var p = Start("--serve");
        p.StandardInput.WriteLine($"{{\"log\": {J(Path.Combine(_dir, "missing.haim"))}, \"out\": {J(Path.Combine(_dir, "x.bin"))}}}");
        p.StandardInput.Flush();
        Assert.StartsWith("error ", p.StandardOutput.ReadLine());
        Assert.False(p.HasExited);

        p.StandardInput.WriteLine(SimGoldenData.ServeLine("defaults", log, Path.Combine(_dir, "ok.bin")));
        p.StandardInput.Flush();
        Assert.StartsWith("ok ", p.StandardOutput.ReadLine());
        p.StandardInput.Close();
        Assert.True(p.WaitForExit(5000));
    }
}
