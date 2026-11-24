#define and choose the dataset
Lab6Data<-read.csv(file.choose(),header=T)
#view the dimensions of the dataset
dim(Lab6Data)
#show the top few rows to view the data
head(Lab6Data)
#remove the first column id
Lab6Data[1]<-NULL
#install library dplyr
install.packages('dplyr')
library(dplyr)
install.packages('reshape2')
library(reshape2)
#generate correlation coefficients matrix
Lab6cor<-as.matrix(cor(Lab6Data))
#melt correlation coefficient matrix to an arrange and sort by its absolute value
#based on this arrange, you can find the largest correlation coefficients
Lab6cormelt<-arrange(melt(Lab6cor), -abs(value))
Lab6cormelt
#assign the self-correlation and upper part of the correlation matrix as zero
Lab6cor[!lower.tri(Lab6cor)] <- 0
#remove highly-correlated variables, with coefficients greater than 0.8
Lab6Data2<-Lab6Data[,!apply(Lab6cor,2,function(x) any(abs(x) > 0.8))]
# check the attribute names of the new and clean dataset
names(Lab6Data2)
#install the package nnet for neural network
install.packages("nnet")
library(nnet)
#set the seed to make sure you can get the same result as mine
set.seed(1000)
#build a neural network model using Phone_sale as target attribute and other attributes as predictor attributes
#the size parameter indicates the number of nodes we wish to use the hidden layer
#the maxit parameter indicates the maximum iterations
Lab6Net<-nnet(Phone_sale ~., data=Lab6Data2, size=8,maxit=10000)
#install the package NeuralNetTools
install.packages('NeuralNetTools')
library(NeuralNetTools)
#plot the neural network model
plotnet(Lab6Net)
#Model Evaluation
#loading required libraries
library("e1071")
install.packages('caret')
library("caret")# set random seed to make the sampling reproducable
set.seed(123)
smp_size<-floor(0.7 * nrow(Lab6Data2))
train_ind<-sample(seq_len(nrow(Lab6Data2)), size = smp_size)
train <- Lab6Data2[train_ind, ]
test <- Lab6Data2[-train_ind, ]
#check the ratio of train set
nrow(train)/nrow(Lab6Data2)
#build a logistic regression model using the train set
LRmodel<-glm(Phone_sale ~., family = "binomial", train)
#apply the model to the test set; probabilities are generated
LRp<-predict(LRmodel, test, type = "response")
#check the summary of those probabilities
summary(LRp)
#because the probabilities are quite small, we reduce the threshold to 0.2
LRpredict<-ifelse(LRp > 0.20, 1, 0)
#generate a simple confusion matrix using the table function
table(LRpredict, test[["Phone_sale"]])
#alternatively we can use confusionMatrix function to get more details
#check the type of both Lrpredict and Phone_sale
typeof(LRpredict)
typeof(test[["Phone_sale"]])
Lrp_class<-as.factor(LRpredict)
confusionMatrix(Lrp_class, as.factor(test[["Phone_sale"]]))
