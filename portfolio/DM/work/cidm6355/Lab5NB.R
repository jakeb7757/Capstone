#define and choose Training and Prediction datasets
Lab5Train<-read.csv(file.choose(), header=T, stringsAsFactors=T)
Lab5Predict<-read.csv(file.choose(), header=T, stringsAsFactors = T)
# view column names and dimensions of the training dataset (notice that dash is changed to dot in R)
names(Lab5Train)
dim(Lab5Train)
#view the summary statistics of the datset
summary(Lab5Train)
# install package e1071
install.packages("e1071")
#invoke the library
library(e1071)
#build a NB model using naiveBayes function and including all attributes
Lab5NB <-naiveBayes(education.spending ~., data=Lab5Train)
#view the NB model generated and conditional probabilities
Lab5NB
#Apply the NB model to the prediciton dataset
Lab5Score <-predict(Lab5NB, Lab5Predict)
#view the prediction result
Lab5Score
# the following three rows of script help us write the prediction value of education.spending ot the prediction dataset
Score<-data.frame(Lab5Score)
Lab5Predict$education.spending<-Score$Lab5Score
Lab5Predict