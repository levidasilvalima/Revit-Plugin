using System;
using System.Reflection;
using Autodesk.Revit.UI;

namespace MoveisLeves
{
    public class App : IExternalApplication
    {
        public const string TabName = "Móveis Leves";

        public Result OnStartup(UIControlledApplication app)
        {
            try { app.CreateRibbonTab(TabName); } catch { /* tab already exists */ }
            RibbonPanel panel = app.CreateRibbonPanel(TabName, "Importar");
            var data = new PushButtonData(
                "ImportarSimplificado",
                "Importar móvel\nsimplificado",
                Assembly.GetExecutingAssembly().Location,
                typeof(ImportCommand).FullName)
            {
                ToolTip = "Importa um móvel do 3D Warehouse (.zip, .dae ou .obj), simplifica a malha com o Blender " +
                          "e cria uma família de Mobiliário leve pronta para posicionar.",
                LongDescription = "Baixe o modelo no 3D Warehouse na opção Collada (.dae / .zip). " +
                                  "Arquivos com várias peças são separados e você escolhe quais importar."
            };
            data.LargeImage = LoadIcon("sofa32.png");
            data.Image = LoadIcon("sofa16.png");
            data.ToolTipImage = LoadIcon("preview256.png");
            panel.AddItem(data);
            return Result.Succeeded;
        }

        static System.Windows.Media.ImageSource LoadIcon(string file)
        {
            try
            {
                string path = System.IO.Path.Combine(
                    System.IO.Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), "icons", file);
                var img = new System.Windows.Media.Imaging.BitmapImage();
                img.BeginInit();
                img.UriSource = new Uri(path);
                img.CacheOption = System.Windows.Media.Imaging.BitmapCacheOption.OnLoad;
                img.EndInit();
                img.Freeze();
                return img;
            }
            catch
            {
                return null;
            }
        }

        public Result OnShutdown(UIControlledApplication app) => Result.Succeeded;
    }
}
