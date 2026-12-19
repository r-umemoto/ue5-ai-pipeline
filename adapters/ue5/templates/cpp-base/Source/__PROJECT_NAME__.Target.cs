using UnrealBuildTool;
using System.Collections.Generic;

public class {{PROJECT_NAME}}Target : TargetRules
{
	public {{PROJECT_NAME}}Target(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.V5;
		IncludeOrderVersion = EngineIncludeOrderVersion.{{UE_INCLUDE_ORDER}};
		ExtraModuleNames.Add("{{PROJECT_NAME}}");
	}
}
