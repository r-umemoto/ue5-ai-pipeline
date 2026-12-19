using UnityEngine;

namespace {{PROJECT_NAME}}
{
    public class GameBootstrap : MonoBehaviour
    {
        [SerializeField] private string initialSceneName = "{{MAP_NAME}}";

        private void Awake()
        {
            Debug.Log($"[{{PROJECT_NAME}}] GameBootstrap initialized (scene: {initialSceneName})");
        }
    }
}
