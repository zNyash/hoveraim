namespace HoverAim.Core.Tests;

public class HoverAimPathsTests
{
    private static Func<string, string?> Env(params (string Key, string Value)[] vars) =>
        key => vars.FirstOrDefault(v => v.Key == key).Value;

    private const string WinLocal = @"C:\Users\Jöhn Doe\AppData\Local";

    [Fact]
    public void LinuxWithoutXdgGivesTodaysPaths()
    {
        var env = Env();
        Assert.Equal("/home/ann/.local/share/hoveraim", HoverAimPaths.DataDirectoryFor(env, false, "/home/ann"));
        Assert.Equal("/home/ann/.config/OpenTabletDriver/settings.json",
            HoverAimPaths.OtdSettingsFileFor(env, false, "/home/ann"));
    }

    [Fact]
    public void LinuxRealDefaultMatchesTheOldHardCodedFolder()
    {
        if (OperatingSystem.IsWindows()) return;
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var xdg = Environment.GetEnvironmentVariable("XDG_DATA_HOME");
        var expected = string.IsNullOrEmpty(xdg) ? Path.Combine(home, ".local", "share") : xdg;
        Assert.Equal(Path.Combine(expected, "hoveraim"), HoverAimPaths.DataDirectory);
    }

    [Fact]
    public void LinuxXdgIsHonoured()
    {
        var env = Env(("XDG_DATA_HOME", "/data/ann"), ("XDG_CONFIG_HOME", "/cfg/ann"));
        Assert.Equal("/data/ann/hoveraim", HoverAimPaths.DataDirectoryFor(env, false, "/home/ann"));
        Assert.Equal("/cfg/ann/OpenTabletDriver/settings.json", HoverAimPaths.OtdSettingsFileFor(env, false, "/home/ann"));
    }

    [Fact]
    public void LinuxRelativeOrEmptyXdgIsIgnored()
    {
        var env = Env(("XDG_DATA_HOME", "rel/dir"), ("XDG_CONFIG_HOME", ""));
        Assert.Equal("/home/ann/.local/share/hoveraim", HoverAimPaths.DataDirectoryFor(env, false, "/home/ann"));
        Assert.Equal("/home/ann/.config/OpenTabletDriver/settings.json",
            HoverAimPaths.OtdSettingsFileFor(env, false, "/home/ann"));
    }

    [Fact]
    public void WindowsUsesLocalAppDataWithSpacesAndNonAscii()
    {
        var env = Env(("LOCALAPPDATA", WinLocal));
        Assert.Equal(WinLocal + @"\HoverAim", HoverAimPaths.DataDirectoryFor(env, true, @"C:\Users\Jöhn Doe"));
        Assert.Equal(WinLocal + @"\OpenTabletDriver\settings.json",
            HoverAimPaths.OtdSettingsFileFor(env, true, @"C:\Users\Jöhn Doe"));
    }

    [Fact]
    public void WindowsWithoutLocalAppDataFallsBackToTheProfile()
    {
        Assert.Equal(@"C:\Users\Jöhn Doe\AppData\Local\HoverAim",
            HoverAimPaths.DataDirectoryFor(Env(), true, @"C:\Users\Jöhn Doe"));
    }
}
